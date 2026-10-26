"""
NFL availability — who is playing this week (model v2, 2026-10-25).

THE INPUT v1 NEVER HAD. Nothing in the first model read an injury report, so a
back promoted by an injury kept his backup volume and the board posted the gap
as an UNDER (Ollie Gordon II, 7.2 carries projected -> 25; Braelon Allen 7.0 ->
24 behind an injured Breece Hall; Tyler Huntley priced on relief volume while
Lamar Jackson was out). FREEZE_LOG 63 measured it: the misses were volume, on
UNDERs, and they grew as injuries piled up.

THE SOURCE IS ESPN'S INJURY FEED, read fresh, the same feed the NBA board reads
(nba/client.injuries). Each entry carries a status:

    Out, Injured Reserve, Suspension, Doubtful, PUP, NFI  ->  OUT
    Questionable                                         ->  active, flagged
    Active                                               ->  active (back off
                                                             the report)

DOUBTFUL IS OUT. A doubtful NFL player plays in roughly one game in five;
pricing his teammates as though he will be there is the more expensive error.

{} ON FAILURE MEANS "NO INFORMATION", never "everyone is healthy". The model
then falls back to who played in the team's last two games (model2.active_set),
which is how a starter already on injured reserve is still seen as gone.
"""

import logging

log = logging.getLogger("baseline.nfl.availability")

OUT_STATUSES = ("out", "injured reserve", "suspension", "suspended", "doubtful",
                "pup", "physically unable to perform", "nfi",
                "non-football injury", "reserve", "inactive")
QUESTIONABLE = ("questionable", "day-to-day", "game time decision")


def is_out(status: str) -> bool:
    s = (status or "").strip().lower()
    return any(s.startswith(x) for x in OUT_STATUSES)


def is_questionable(status: str) -> bool:
    s = (status or "").strip().lower()
    return any(s.startswith(x) for x in QUESTIONABLE)


def injuries() -> dict:
    """{normalised player name: entry} from ESPN's NFL injury report, read FRESH.

    Each entry: {name, status, team, position, detail, reported, comment}.
    No cache on purpose — the game-day rescan reads it right before it posts.
    """
    try:
        from core import proxy as _px
        from . import client as _c
        from .usage import _norm_player
        r = _px.get(f"{_c.ESPN}/injuries", "nfl", headers=_c._ESPN_HEADERS,
                    timeout=_c.TIMEOUT)
        if r is None:
            log.warning("nfl injuries: request failed (proxy and direct)")
            return {}
        r.raise_for_status()
        out = {}
        for team in (r.json() or {}).get("injuries") or []:
            for it in (team.get("injuries") or []):
                ath = it.get("athlete") or {}
                nm = ath.get("displayName") or ""
                if not nm:
                    continue
                at = ath.get("team") if isinstance(ath.get("team"), dict) else {}
                pos = ath.get("position")
                out[_norm_player(nm)] = {
                    "name": nm,
                    "status": (it.get("status") or "").strip(),
                    "team": _c.normalize_team(at.get("abbreviation") or ""),
                    "position": (pos.get("abbreviation") if isinstance(pos, dict)
                                 else (pos or "")),
                    "detail": ((it.get("details") or {}).get("type") or ""),
                    "reported": str(it.get("date") or "")[:16] or None,
                    "comment": (it.get("shortComment") or "")[:200],
                }
        log.info("nfl injuries: %d player(s) listed, %d out", len(out),
                 sum(1 for v in out.values() if is_out(v["status"])))
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nfl injuries failed: %s", str(exc)[:160])
        return {}


def out_keys(team: str, inj: dict) -> set:
    """Normalised names on `team` the report has OUT (incl. doubtful)."""
    from .client import normalize_team
    t = normalize_team(team or "")
    return {k for k, v in (inj or {}).items()
            if v.get("team") == t and is_out(v.get("status"))}


def questionable_keys(team: str, inj: dict) -> set:
    from .client import normalize_team
    t = normalize_team(team or "")
    return {k for k, v in (inj or {}).items()
            if v.get("team") == t and is_questionable(v.get("status"))}
