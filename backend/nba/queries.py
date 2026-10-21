"""
Read-only lookups over the cached NBA game logs — autocomplete, form, history.

ENTIRELY LOCAL. Every function here reads the frame client.load() already holds
in memory, so an autocomplete answers in well under Discord's ~3s deadline and a
form request costs no network at all. Nothing here fetches.

Never raises (Rule 2): an autocomplete that throws shows the user "Loading
options failed", which is worse than an empty list.
"""

import logging

log = logging.getLogger("baseline.nba.queries")


def _frame(season: int = None):
    """The newest game-log frame with rows in it, or None."""
    from . import client as _c
    s = season or _c.current_season()
    df = _c.load("player_game_logs", s)
    if not len(df):
        df = _c.load("player_game_logs", s - 1)
    return df if len(df) else None


def search_players(query: str, limit: int = 25, season: int = None) -> list:
    """[{name, team, games}] matching `query`, most-played first.

    Matches on the NORMALISED name, so "jokic" finds "Nikola Jokic" and
    "doncic" finds "Luka Doncic" without the user reproducing the accents the
    books themselves disagree about.
    """
    from . import client as _c
    try:
        q = _c._norm_name(query or "")
        if len(q) < 2:
            return []
        df = _frame(season)
        if df is None:
            return []
        d = df[["player_name", "team_abbreviation"]].copy()
        d["_k"] = d["player_name"].astype(str).map(_c._norm_name)
        d = d[d["_k"].str.contains(q, regex=False, na=False)]
        if not len(d):
            return []
        g = d.groupby(["player_name", "team_abbreviation"]).size().reset_index(
            name="games")
        g = g.sort_values("games", ascending=False)
        out, seen = [], set()
        for _, r in g.iterrows():
            nm = str(r["player_name"])
            if nm in seen:
                continue
            seen.add(nm)
            out.append({"name": nm,
                        "team": _c.normalize_team(str(r["team_abbreviation"])),
                        "games": int(r["games"])})
            if len(out) >= limit:
                break
        return out
    except Exception:  # noqa: BLE001 — Rule 2
        log.exception("nba search_players failed")
        return []


# The thirty clubs in stats.nba.com's codes — the form every NBA table here is
# keyed on (client.normalize_team) — for the /nbaprop opponent picker.
TEAMS = {
    "ATL": "Atlanta Hawks", "BOS": "Boston Celtics", "BKN": "Brooklyn Nets",
    "CHA": "Charlotte Hornets", "CHI": "Chicago Bulls", "CLE": "Cleveland Cavaliers",
    "DAL": "Dallas Mavericks", "DEN": "Denver Nuggets", "DET": "Detroit Pistons",
    "GSW": "Golden State Warriors", "HOU": "Houston Rockets", "IND": "Indiana Pacers",
    "LAC": "LA Clippers", "LAL": "Los Angeles Lakers", "MEM": "Memphis Grizzlies",
    "MIA": "Miami Heat", "MIL": "Milwaukee Bucks", "MIN": "Minnesota Timberwolves",
    "NOP": "New Orleans Pelicans", "NYK": "New York Knicks", "OKC": "Oklahoma City Thunder",
    "ORL": "Orlando Magic", "PHI": "Philadelphia 76ers", "PHX": "Phoenix Suns",
    "POR": "Portland Trail Blazers", "SAC": "Sacramento Kings", "SAS": "San Antonio Spurs",
    "TOR": "Toronto Raptors", "UTA": "Utah Jazz", "WAS": "Washington Wizards",
}


def search_teams(query: str, limit: int = 25) -> list:
    """Teams matching an abbreviation OR a club name — nfl.queries.search_teams
    for the NBA, so "warriors" finds GSW and "gs" does too."""
    q = (query or "").strip().lower()
    out = []
    for abbr, name in sorted(TEAMS.items(), key=lambda kv: kv[1]):
        if not q or q in abbr.lower() or q in name.lower():
            out.append({"abbr": abbr, "name": name})
        if len(out) >= limit:
            break
    return out


def player_team(player: str, season: int = None) -> str:
    """Who he plays for now: the team on his latest game-log row, '' when
    unknown. An opponent picked in /nbaprop is matched against this team's
    schedule when the book's board does not list him."""
    from . import client as _c
    try:
        key = _c._norm_name(player or "")
        # This season first, then last: in October a player whose club has
        # not played yet is only in last season's log.
        for df in _frames("player_game_logs", 2):
            if "team_abbreviation" not in df.columns:
                continue
            d = df[df["player_name"].astype(str).map(_c._norm_name) == key]
            if len(d):
                last = d.sort_values("game_date", ascending=False).iloc[0]
                return _c.normalize_team(str(last["team_abbreviation"] or ""))
        return ""
    except Exception:  # noqa: BLE001 — Rule 2
        log.exception("nba player_team failed")
        return ""


def recent_games(player: str, n: int = 20, season: int = None) -> list:
    """The player's last `n` games, newest first, as plain dicts."""
    from . import client as _c
    try:
        df = _frame(season)
        if df is None:
            return []
        key = _c._norm_name(player or "")
        d = df[df["player_name"].astype(str).map(_c._norm_name) == key]
        if not len(d):
            return []
        d = d.sort_values("game_date", ascending=False).head(max(1, int(n)))
        cols = [c for c in ("game_date", "matchup", "wl", "min", "pts", "reb",
                            "ast", "fg3m", "nba_fantasy_pts")
                if c in d.columns]
        return d[cols].to_dict("records")
    except Exception:  # noqa: BLE001 — Rule 2
        log.exception("nba recent_games failed")
        return []


def _frames(dataset: str, seasons: int = 2) -> list:
    """The dataset's regular-season frames for the current season and the
    ones before it, newest first, skipping any that are empty. In October the
    current season's frame is empty or a few games deep, so a question about
    "past meetings" has to reach back a season to have an answer."""
    from . import client as _c
    cur = _c.current_season()
    out = []
    for s in range(cur, cur - max(1, int(seasons)), -1):
        try:
            df = _c.load(dataset, s)
        except Exception:  # noqa: BLE001 — one missing season is not an error
            continue
        if df is not None and len(df):
            out.append(df)
    return out


def _matchup_opponent(matchup) -> str:
    """'LAL vs. UTA' -> 'UTA', 'LAL @ GSW' -> 'GSW'. The opponent is always
    the last token of the matchup string, whichever side was home."""
    s = str(matchup or "").strip()
    if not s:
        return ""
    return s.replace("vs.", "@").split("@")[-1].strip().upper()


def _matchup_home(matchup) -> bool:
    return "vs." in str(matchup or "")


# ── /api/nba/h2h ─────────────────────────────────────────────────────────────
def head_to_head(team: str, opponent: str, limit: int = 8,
                 seasons: int = 2) -> dict:
    """Past meetings between two clubs — the NBA answer to tennis's /h2h.

    From the TEAM game log, one row per team per game: the team's points are
    `pts` and the opponent's are pts − plus_minus, so one row carries the
    whole score. Regular season only; the preseason frame is never mixed in
    (see client.load), so an exhibition cannot count as a meeting.
    """
    from . import client as _c
    import pandas as pd
    try:
        a, b = _c.normalize_team(team or ""), _c.normalize_team(opponent or "")
        if not a or not b:
            return {}
        empty = {"team_a": a, "team_b": b, "a_wins": 0, "b_wins": 0,
                 "total": 0, "meetings": []}
        frames = _frames("team_game_logs", seasons)
        if not frames:
            return empty
        df = pd.concat(frames, ignore_index=True)
        if "team_abbreviation" not in df.columns or "matchup" not in df.columns:
            return empty
        d = df[df["team_abbreviation"].astype(str).map(_c.normalize_team) == a].copy()
        d["_opp"] = d["matchup"].map(_matchup_opponent).map(_c.normalize_team)
        d = d[d["_opp"] == b].sort_values("game_date")
        out, aw, bw = [], 0, 0
        for _, r in d.iterrows():
            try:
                pts = float(r["pts"])
            except (TypeError, ValueError):
                continue
            pm = r.get("plus_minus")
            opp_pts = None if pd.isna(pm) else int(round(pts - float(pm)))
            won = str(r.get("wl") or "").upper() == "W"
            if won:
                aw += 1
            else:
                bw += 1
            out.append({"date": str(r["game_date"])[:10],
                        "season": str(r.get("season_year") or ""),
                        "home": _matchup_home(r["matchup"]),
                        "matchup": str(r["matchup"]),
                        "a_pts": int(pts), "b_pts": opp_pts,
                        "winner": a if won else b})
        return {"team_a": a, "team_b": b, "a_wins": aw, "b_wins": bw,
                "total": len(out), "meetings": out[-max(1, int(limit)):]}
    except Exception:  # noqa: BLE001 — Rule 2
        log.exception("nba head_to_head failed")
        return {}


# ── /api/nba/history — HIS GAMES AGAINST THIS OPPONENT ───────────────────────
def player_vs_opponent(player: str, opponent: str = None, stat: str = None,
                       line=None, n: int = 12, seasons: int = 2) -> dict:
    """His last `n` games against `opponent` (newest first), each with the
    counting stats and the prop's value, plus a tally against `line`. With no
    opponent: his last `n` games against anyone.

    Combos are summed from their components exactly as recap.RESULT_COL does,
    so "cleared" here means what a graded result means.
    """
    from . import client as _c
    from .recap import RESULT_COL
    import pandas as pd
    try:
        key = _c._norm_name(player or "")
        opp = _c.normalize_team(opponent or "") if opponent else ""
        if not key:
            return {}
        frames = _frames("player_game_logs", seasons)
        if not frames:
            return {}
        df = pd.concat(frames, ignore_index=True)
        d = df[df["player_name"].astype(str).map(_c._norm_name) == key].copy()
        if not len(d):
            return {}
        d["_opp"] = d["matchup"].map(_matchup_opponent).map(_c.normalize_team)
        if opp:
            d = d[d["_opp"] == opp]
        d = d.sort_values("game_date", ascending=False).head(max(1, int(n)))
        cols = tuple(RESULT_COL.get(stat, (stat,))) if stat else ()
        if cols and not all(c in d.columns for c in cols):
            cols = ()
        games = []
        for _, r in d.iterrows():
            g = {"game_date": str(r["game_date"])[:10],
                 "matchup": str(r["matchup"]),
                 "opponent": str(r["_opp"]),
                 "home": _matchup_home(r["matchup"]),
                 "season": str(r.get("season_year") or ""),
                 "wl": str(r.get("wl") or "")}
            for c in ("min", "pts", "reb", "ast", "fg3m", "nba_fantasy_pts"):
                v = r.get(c)
                g[c] = None if v is None or pd.isna(v) else float(v)
            if cols:
                try:
                    g["value"] = float(sum(float(r.get(c) or 0) for c in cols))
                except (TypeError, ValueError):
                    g["value"] = None
            else:
                g["value"] = None
            games.append(g)
        vals = [g["value"] for g in games if isinstance(g["value"], float)]
        out = {"player": player, "opponent": opp or None, "stat": stat,
               "line": line, "games": games, "n": len(games),
               "mean": round(sum(vals) / len(vals), 1) if vals else None}
        if line is not None and vals:
            ln = float(line)
            out["over"] = sum(1 for v in vals if v > ln)
            out["under"] = sum(1 for v in vals if v < ln)
            out["push"] = sum(1 for v in vals if v == ln)
        return out
    except Exception:  # noqa: BLE001 — Rule 2
        log.exception("nba player_vs_opponent failed")
        return {}


def line_history(player: str, stat: str, line: float, n: int = 20,
                 season: int = None) -> dict:
    """How often the player cleared `line` in his last `n`.

    Combos are summed from their components, exactly as recap.RESULT_COL does,
    so "cleared" here means the same thing a graded result means. A separate
    definition is how a history screen ends up disagreeing with the record.
    """
    from .recap import RESULT_COL
    try:
        rows = recent_games(player, n=n, season=season)
        cols = RESULT_COL.get(stat, (stat,))
        vals = []
        for r in rows:
            try:
                vals.append(float(sum(float(r.get(c) or 0) for c in cols)))
            except (TypeError, ValueError):
                continue
        if not vals:
            return {"player": player, "stat": stat, "line": line, "n": 0,
                    "over": 0, "push": 0, "values": []}
        over = sum(1 for v in vals if v > line)
        push = sum(1 for v in vals if v == line)
        return {"player": player, "stat": stat, "line": line, "n": len(vals),
                "over": over, "push": push, "under": len(vals) - over - push,
                "rate": over / len(vals), "values": vals}
    except Exception:  # noqa: BLE001 — Rule 2
        log.exception("nba line_history failed")
        return {"player": player, "stat": stat, "line": line, "n": 0,
                "over": 0, "push": 0, "values": []}
