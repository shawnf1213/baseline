"""
CS2 corpus + shadow log — SQLAlchemy tables on their OWN metadata.

SEPARATE TABLES, SAME DATABASE — the nba_picks / nfl_picks rule. Every table
here is cs2_*; nothing is a `sport` column on a shared table, so no tennis or
NBA query can ever pool a CS2 row (NORTH_STAR rule 3). The shadow log also
carries sport="cs2" on every row, for any consumer that unions records.

OWN METADATA, NOT database.Base. src/database.py is not edited: these tables
are created by `init()` with a separate `Base.metadata.create_all` against
whichever engine it is given —
    init("sqlite:///path.sqlite")   a local file (backfill, analysis)
    init("sqlite://")               in-memory (tests)
    init()                          ESPORTS_DB_URL if set, else the backend's
                                    own engine once database.init_db() ran
create_all is CREATE TABLE IF NOT EXISTS — it never drops or alters data.

IDEMPOTENT. Every write is a merge on the primary key: re-running a backfill
over the same window rewrites the same rows and adds none. Natural keys:
    cs2_matches       bo3 match id
    cs2_maps          bo3 game id (one map)
    cs2_player_maps   (bo3 game id, bo3 player id)
    cs2_players       bo3 player id
    cs2_teams         bo3 team id
    cs2_shadow        autoincrement, unique on
                      (slate_date, book, player_key, market, line, model_version)

DEGRADES, NEVER RAISES into a caller (Rule 2): with no engine every reader
returns an empty result and every writer returns 0.
"""
from __future__ import annotations

import datetime as _dt
import json as _json
import logging
import os

log = logging.getLogger("baseline.esports.cs2.store")

SPORT = "cs2"

_engine = None
_Session = None
_own_engine = False     # True when init() created the engine (safe to dispose on re-init)

try:
    from sqlalchemy import (Column, Float, Integer, String, Text, UniqueConstraint,
                            create_engine, func, inspect, select)
    from sqlalchemy.orm import declarative_base, sessionmaker
    from sqlalchemy.pool import StaticPool
    Base = declarative_base()
    _SA_OK = True
except Exception:  # noqa: BLE001
    _SA_OK = False
    Base = object  # type: ignore


if _SA_OK:
    class Cs2Match(Base):
        __tablename__ = "cs2_matches"
        id = Column(Integer, primary_key=True, autoincrement=False)
        slug = Column(String)
        status = Column(String)
        start = Column(String, index=True)          # ISO-8601 UTC, as bo3 gives it
        end = Column(String)
        bo_type = Column(Integer)
        tier = Column(String, index=True)
        tier_rank = Column(Integer)
        team1_id = Column(Integer, index=True)
        team2_id = Column(Integer, index=True)
        team1_score = Column(Integer)
        team2_score = Column(Integer)
        winner_team_id = Column(Integer)
        loser_team_id = Column(Integer)
        tournament_id = Column(Integer)
        tournament = Column(String)
        tournament_tier = Column(String)
        event_type = Column(String)                 # lan / online
        round_name = Column(String)
        stage_id = Column(Integer)
        parsed_status = Column(String)
        maps_total = Column(Integer, default=0)      # maps finished on bo3
        maps_loaded = Column(Integer, default=0)     # maps whose player stats are stored
        done = Column(Integer, default=0)            # 1 = every finished map has stats
        attempts = Column(Integer, default=0)
        fetched_at = Column(String)

    class Cs2Map(Base):
        __tablename__ = "cs2_maps"
        id = Column(Integer, primary_key=True, autoincrement=False)   # bo3 game id
        match_id = Column(Integer, index=True)
        number = Column(Integer)                     # 1 = map 1 of the series
        map = Column(String, index=True)             # 'dust2'
        status = Column(String)
        begin_at = Column(String)
        tier = Column(String)
        rounds = Column(Integer)
        team1_id = Column(Integer)
        team2_id = Column(Integer)
        team1_rounds = Column(Integer)
        team2_rounds = Column(Integer)
        winner_team_id = Column(Integer, index=True)
        loser_team_id = Column(Integer, index=True)
        stats_loaded = Column(Integer, default=0)

    class Cs2PlayerMap(Base):
        __tablename__ = "cs2_player_maps"
        game_id = Column(Integer, primary_key=True, autoincrement=False)
        player_id = Column(Integer, primary_key=True, autoincrement=False)  # bo3 player id; -steam id if unlinked
        match_id = Column(Integer, index=True)
        number = Column(Integer)
        map = Column(String, index=True)
        date = Column(String, index=True)            # map begin (or match start), ISO UTC
        tier = Column(String)
        nickname = Column(String)
        team_id = Column(Integer, index=True)
        opponent_id = Column(Integer, index=True)
        won = Column(Integer)
        rounds = Column(Integer)
        team_rounds = Column(Integer)
        opp_rounds = Column(Integer)
        kills = Column(Integer)
        deaths = Column(Integer)
        assists = Column(Integer)
        headshots = Column(Integer)
        first_kills = Column(Integer)
        first_deaths = Column(Integer)
        trade_kills = Column(Integer)
        trade_deaths = Column(Integer)
        kast = Column(Float)
        adr = Column(Float)
        rating = Column(Float)
        clutches = Column(Integer)
        damage = Column(Integer)
        multi2 = Column(Integer)
        multi3 = Column(Integer)
        multi4 = Column(Integer)
        multi5 = Column(Integer)
        steam_profile_id = Column(Integer)
        stat_id = Column(Integer)

    class Cs2Player(Base):
        __tablename__ = "cs2_players"
        id = Column(Integer, primary_key=True, autoincrement=False)
        slug = Column(String)
        nickname = Column(String, index=True)
        team_id = Column(Integer, index=True)
        is_coach = Column(Integer, default=0)
        updated_at = Column(String)

    class Cs2Team(Base):
        __tablename__ = "cs2_teams"
        id = Column(Integer, primary_key=True, autoincrement=False)
        slug = Column(String)
        name = Column(String, index=True)
        acronym = Column(String)
        rank = Column(Integer)
        updated_at = Column(String)

    class Cs2Shadow(Base):
        """Projections logged in SHADOW. Never posted (NORTH_STAR rule 4)."""
        __tablename__ = "cs2_shadow"
        __table_args__ = (UniqueConstraint("slate_date", "book", "player_key", "market", "line",
                                           "model_version", name="uq_cs2_shadow"),)
        id = Column(Integer, primary_key=True, autoincrement=True)
        sport = Column(String, default=SPORT, nullable=False)
        created_at = Column(String)
        slate_date = Column(String, index=True)      # ET date of the match
        book = Column(String)
        player = Column(String)
        player_key = Column(String, index=True)
        player_id = Column(Integer)
        team = Column(String)
        opponent = Column(String)
        match_id = Column(Integer)
        start = Column(String)
        market = Column(String)                      # kills_m12 / hs_m12 / kills_m1 / hs_m1
        line = Column(Float)
        mean = Column(Float)
        p_over = Column(Float)
        p_under = Column(Float)
        p_push = Column(Float)
        lean = Column(String)
        model_version = Column(String)
        inputs = Column(Text)                        # JSON: the model's inputs, kept
        result = Column(String, default="PENDING")   # W / L / PUSH / VOID, from the lean's side
        actual = Column(Float)
        graded_at = Column(String)

    TABLES = {"matches": Cs2Match, "maps": Cs2Map, "player_maps": Cs2PlayerMap,
              "players": Cs2Player, "teams": Cs2Team, "shadow": Cs2Shadow}
else:  # pragma: no cover
    TABLES = {}


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


# ── engine ───────────────────────────────────────────────────────────────────
def init(url: str = None):
    """Bind the store to an engine and create its tables. Returns the engine
    or None (no SQLAlchemy / no database) — never raises."""
    global _engine, _Session
    if not _SA_OK:
        return None
    try:
        eng = None
        url = url or os.getenv("ESPORTS_DB_URL") or None
        if url:
            if url.startswith("sqlite"):
                kw = {"connect_args": {"check_same_thread": False}}
                if url in ("sqlite://", "sqlite:///:memory:"):
                    kw["poolclass"] = StaticPool
                eng = create_engine(url, **kw)
            else:
                eng = create_engine(url, pool_pre_ping=True, pool_recycle=300)
        else:
            try:
                from src import database as _db
                if _db.is_ready():
                    eng = _db._engine
            except Exception:  # noqa: BLE001
                eng = None
        if eng is None:
            return None
        Base.metadata.create_all(eng)   # CREATE TABLE IF NOT EXISTS — never drops
        global _own_engine
        if _engine is not None and _engine is not eng and _own_engine:
            try:
                _engine.dispose()       # an engine this store made itself; never the backend's
            except Exception:  # noqa: BLE001
                pass
        _own_engine = bool(url)
        _engine = eng
        _Session = sessionmaker(bind=eng, expire_on_commit=False)
        return eng
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("cs2 store init failed: %s", exc)
        return None


def ready() -> bool:
    return _Session is not None


def _cols(cls) -> set:
    return {c.key for c in inspect(cls).mapper.column_attrs}


def upsert(table: str, rows: list) -> int:
    """Merge rows (dicts) into one table on its primary key. Returns rows written."""
    if not rows or _Session is None:
        return 0
    cls = TABLES[table]
    keep = _cols(cls)
    n = 0
    try:
        with _Session() as s:
            for r in rows:
                if not r:
                    continue
                s.merge(cls(**{k: v for k, v in r.items() if k in keep}))
                n += 1
            s.commit()
        return n
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("cs2 store upsert %s failed: %s", table, str(exc)[:200])
        return 0


# ── writers used by the backfill ─────────────────────────────────────────────
def save_match(detail: dict, stats_by_game: dict) -> dict:
    """Store one match: its row, its teams, its maps and every player row of
    every map whose stats were fetched. `stats_by_game` = {game_id: [parsed
    player rows]} (from client.game_stats). Returns counts written."""
    m = dict(detail.get("match") or {})
    maps = detail.get("maps") or []
    teams = [t for t in (detail.get("teams") or []) if t.get("id")]
    when = _now()
    finished = [g for g in maps if g.get("status") == "finished" or g.get("state") == "done"]
    loaded = 0
    pm_rows, players, team_seen = [], {}, {t["id"]: t for t in teams}
    map_rows = []
    for g in maps:
        rows = stats_by_game.get(g.get("id")) or []
        has = bool(rows)
        loaded += 1 if (has and g in finished) else 0
        map_rows.append({**{k: g.get(k) for k in ("id", "match_id", "number", "map", "status", "begin_at",
                                                    "rounds", "team1_id", "team2_id", "team1_rounds",
                                                    "team2_rounds", "winner_team_id", "loser_team_id")},
                         "tier": m.get("tier"), "stats_loaded": 1 if has else 0})
        for r in rows:
            if r.get("is_coach"):
                continue
            pid = r.get("player_id") or (-(r.get("steam_profile_id") or 0) or None)
            if pid is None:
                continue
            tid = r.get("team_id")
            opp = None
            if tid is not None and g.get("team1_id") is not None:
                opp = g.get("team2_id") if tid == g.get("team1_id") else (
                    g.get("team1_id") if tid == g.get("team2_id") else None)
            team_r = opp_r = None
            if tid is not None and tid == g.get("team1_id"):
                team_r, opp_r = g.get("team1_rounds"), g.get("team2_rounds")
            elif tid is not None and tid == g.get("team2_id"):
                team_r, opp_r = g.get("team2_rounds"), g.get("team1_rounds")
            pm_rows.append({
                "game_id": g.get("id"), "player_id": pid, "match_id": m.get("id"),
                "number": g.get("number"), "map": g.get("map"),
                "date": g.get("begin_at") or m.get("start"), "tier": m.get("tier"),
                "nickname": r.get("nickname"), "team_id": tid, "opponent_id": opp,
                "won": 1 if r.get("won") else 0, "rounds": g.get("rounds"),
                "team_rounds": team_r, "opp_rounds": opp_r,
                **{k: r.get(k) for k in ("kills", "deaths", "assists", "headshots", "first_kills",
                                         "first_deaths", "trade_kills", "trade_deaths", "kast", "adr",
                                         "rating", "clutches", "damage", "multi2", "multi3", "multi4",
                                         "multi5", "steam_profile_id", "stat_id")},
            })
            if r.get("player_id"):
                players[r["player_id"]] = {"id": r["player_id"], "slug": r.get("slug"),
                                           "nickname": r.get("nickname"), "team_id": tid,
                                           "is_coach": 0, "updated_at": when}
            if tid and tid not in team_seen:
                team_seen[tid] = {"id": tid, "slug": r.get("team_slug"), "name": r.get("team_name"),
                                  "rank": r.get("team_rank")}
    m.update(maps_total=len(finished), maps_loaded=loaded,
             done=1 if (finished and loaded == len(finished)) else 0, fetched_at=when)
    out = {
        "teams": upsert("teams", [{**t, "updated_at": when} for t in team_seen.values()]),
        "players": upsert("players", list(players.values())),
        "maps": upsert("maps", map_rows),
        "player_maps": upsert("player_maps", pm_rows),
    }
    prev = match_state(m.get("id")) or {}
    m["attempts"] = int(prev.get("attempts") or 0) + 1
    out["matches"] = upsert("matches", [m])
    return out


# ── readers ──────────────────────────────────────────────────────────────────
def _as_dict(obj) -> dict:
    return {c.key: getattr(obj, c.key) for c in inspect(obj).mapper.column_attrs}


def match_state(match_id) -> dict:
    if _Session is None or match_id is None:
        return None
    try:
        with _Session() as s:
            o = s.get(TABLES["matches"], int(match_id))
            return _as_dict(o) if o else None
    except Exception:  # noqa: BLE001
        return None


def rows(table: str, where: dict = None, order_by: str = None, desc: bool = False,
         limit: int = None, since: str = None, date_col: str = None) -> list:
    """Generic read: equality filters, optional ISO `since` on date_col."""
    if _Session is None:
        return []
    cls = TABLES[table]
    try:
        q = select(cls)
        for k, v in (where or {}).items():
            col = getattr(cls, k)
            q = q.where(col.in_(list(v))) if isinstance(v, (list, tuple, set)) else q.where(col == v)
        if since and date_col:
            q = q.where(getattr(cls, date_col) >= since)
        if order_by:
            col = getattr(cls, order_by)
            q = q.order_by(col.desc() if desc else col.asc())
        if limit:
            q = q.limit(int(limit))
        with _Session() as s:
            return [_as_dict(o) for o in s.execute(q).scalars().all()]
    except Exception as exc:  # noqa: BLE001
        log.warning("cs2 store read %s failed: %s", table, str(exc)[:160])
        return []


def player_maps(player_id: int = None, team_id: int = None, since: str = None, limit: int = None) -> list:
    """Per-map player rows, newest first."""
    where = {}
    if player_id is not None:
        where["player_id"] = int(player_id)
    if team_id is not None:
        where["team_id"] = int(team_id)
    return rows("player_maps", where, order_by="date", desc=True, limit=limit, since=since, date_col="date")


def all_player_maps(since: str = None) -> list:
    return rows("player_maps", order_by="date", desc=True, since=since, date_col="date")


def team_maps(team_id: int, since: str = None) -> list:
    """Every stored map a team played, from its point of view, newest first:
    {game_id, match_id, number, map, date, won, team_rounds, opp_rounds, opponent_id}."""
    if _Session is None or team_id is None:
        return []
    tid = int(team_id)
    out = []
    for g in rows("maps", order_by="begin_at", desc=True, since=since, date_col="begin_at"):
        if g.get("team1_id") == tid:
            tr, orr, opp = g.get("team1_rounds"), g.get("team2_rounds"), g.get("team2_id")
        elif g.get("team2_id") == tid:
            tr, orr, opp = g.get("team2_rounds"), g.get("team1_rounds"), g.get("team1_id")
        else:
            continue
        out.append({"game_id": g["id"], "match_id": g.get("match_id"), "number": g.get("number"),
                    "map": g.get("map"), "date": g.get("begin_at"),
                    "won": (g.get("winner_team_id") == tid) if g.get("winner_team_id") else None,
                    "team_rounds": tr, "opp_rounds": orr, "opponent_id": opp})
    return out


def teams() -> dict:
    return {t["id"]: t for t in rows("teams")}


def players() -> list:
    return rows("players")


def counts() -> dict:
    if _Session is None:
        return {}
    out = {}
    try:
        with _Session() as s:
            for name, cls in TABLES.items():
                out[name] = s.execute(select(func.count()).select_from(cls)).scalar() or 0
    except Exception as exc:  # noqa: BLE001
        log.warning("cs2 store counts failed: %s", str(exc)[:160])
    return out


# ── shadow log ───────────────────────────────────────────────────────────────
def log_shadow(proj_rows: list) -> int:
    """Insert shadow projections; a row already logged (same slate, book,
    player, market, line, model version) is left as it was — the first price
    of the day stands, the nba/ store rule. Returns rows inserted."""
    if not proj_rows or _Session is None:
        return 0
    cls = TABLES["shadow"]
    keep = _cols(cls)
    n = 0
    try:
        with _Session() as s:
            for r in proj_rows:
                key = (r.get("slate_date"), r.get("book"), r.get("player_key"), r.get("market"),
                       r.get("line"), r.get("model_version"))
                exists = s.execute(select(cls.id).where(
                    cls.slate_date == key[0], cls.book == key[1], cls.player_key == key[2],
                    cls.market == key[3], cls.line == key[4], cls.model_version == key[5])).first()
                if exists:
                    continue
                row = {k: v for k, v in r.items() if k in keep and k != "id"}
                if isinstance(row.get("inputs"), (dict, list)):
                    row["inputs"] = _json.dumps(row["inputs"], default=str)
                row["sport"] = SPORT
                row.setdefault("created_at", _now())
                row.setdefault("result", "PENDING")
                s.add(cls(**row))
                n += 1
            s.commit()
        return n
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("cs2 shadow log failed: %s", str(exc)[:200])
        return 0


def shadow_rows(slate_date: str = None, result: str = None) -> list:
    where = {}
    if slate_date:
        where["slate_date"] = slate_date
    if result:
        where["result"] = result
    return rows("shadow", where, order_by="id")


def grade_shadow(shadow_id: int, actual: float) -> bool:
    """Grade one shadow row from the lean's side. W/L/PUSH; no posting."""
    if _Session is None:
        return False
    try:
        with _Session() as s:
            o = s.get(TABLES["shadow"], int(shadow_id))
            if o is None or o.line is None or actual is None:
                return False
            a = float(actual)
            if a == o.line:
                res = "PUSH"
            elif (a > o.line) == (o.lean == "OVER"):
                res = "W"
            else:
                res = "L"
            o.actual, o.result, o.graded_at = a, res, _now()
            s.commit()
            return True
    except Exception as exc:  # noqa: BLE001
        log.warning("cs2 shadow grade failed: %s", str(exc)[:160])
        return False
