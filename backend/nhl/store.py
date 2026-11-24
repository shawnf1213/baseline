"""
NHL corpus — SQLAlchemy tables on their OWN metadata (the esports/cs2 store).

SEPARATE TABLES, SAME DATABASE — the nba_picks / nfl_picks rule. Every table
here is nhl_*; nothing is a `sport` column on a shared table, so no tennis,
NBA or NFL query can ever pool an NHL row (NORTH_STAR rule 3).

OWN METADATA, NOT database.Base. src/database.py is not edited: these tables
are created by `init()` with a separate `Base.metadata.create_all` against
whichever engine it is given —
    init("sqlite:///path.sqlite")   a local file (backfill, backtest)
    init("sqlite://")               in-memory (tests)
    init()                          NHL_DB_URL if set, else the backend's own
                                    engine once database.init_db() ran, else
                                    the local backfill file if it exists
create_all is CREATE TABLE IF NOT EXISTS — it never drops or alters data.

IDEMPOTENT. Every write is a merge on the natural key, so re-running a
backfill over the same window rewrites the same rows and adds none:
    nhl_games          NHL game id (2026020373: season, 02 = regular, number)
    nhl_player_games   (game id, player id) — one skater in one game
    nhl_goalie_games   (game id, player id) — one goalie appearance
    nhl_players        NHL player id (full names, from the stats API)
    nhl_teams          team abbreviation (TOR, VGK, …)

DEGRADES, NEVER RAISES into a caller (Rule 2): with no engine every reader
returns an empty result and every writer returns 0.
"""
from __future__ import annotations

import datetime as _dt
import logging
import os

log = logging.getLogger("baseline.nhl.store")

SPORT = "nhl"
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_data")
LOCAL_DB_PATH = os.path.join(DATA_DIR, "nhl.sqlite")
LOCAL_DB_URL = "sqlite:///" + LOCAL_DB_PATH.replace("\\", "/")

_engine = None
_Session = None
_own_engine = False

try:
    from sqlalchemy import Column, Float, Integer, String, create_engine, func, inspect, select
    from sqlalchemy.orm import declarative_base, sessionmaker
    from sqlalchemy.pool import StaticPool
    Base = declarative_base()
    _SA_OK = True
except Exception:  # noqa: BLE001
    _SA_OK = False
    Base = object  # type: ignore


if _SA_OK:
    class NhlGame(Base):
        __tablename__ = "nhl_games"
        id = Column(Integer, primary_key=True, autoincrement=False)
        season = Column(Integer, index=True)          # 20252026
        game_type = Column(Integer, index=True)       # 2 = regular season
        date = Column(String, index=True)             # local game date, YYYY-MM-DD
        start_utc = Column(String)
        state = Column(String)                        # FUT / LIVE / FINAL / OFF
        home = Column(String, index=True)             # abbreviation
        away = Column(String, index=True)
        home_score = Column(Integer)
        away_score = Column(Integer)
        home_sog = Column(Integer)                    # team SOG (includes empty-net shots)
        away_sog = Column(Integer)
        last_period = Column(String)                  # REG / OT / SO
        periods = Column(Integer)
        neutral_site = Column(Integer, default=0)
        venue = Column(String)
        done = Column(Integer, default=0)             # 1 = final boxscore with players stored
        attempts = Column(Integer, default=0)
        fetched_at = Column(String)

    class NhlPlayerGame(Base):
        __tablename__ = "nhl_player_games"
        game_id = Column(Integer, primary_key=True, autoincrement=False)
        player_id = Column(Integer, primary_key=True, autoincrement=False)
        date = Column(String, index=True)
        season = Column(Integer, index=True)
        team = Column(String, index=True)
        opponent = Column(String)
        home = Column(Integer)                        # 1 = home side
        position = Column(String)                     # C / L / R / D
        pos_group = Column(String)                    # F / D
        name_short = Column(String)                   # the boxscore's "J. Staal"
        toi = Column(Float)                           # minutes
        shifts = Column(Integer)
        sog = Column(Integer)
        goals = Column(Integer)
        assists = Column(Integer)
        points = Column(Integer)
        hits = Column(Integer)
        blocks = Column(Integer)
        pim = Column(Integer)
        plus_minus = Column(Integer)
        pp_goals = Column(Integer)
        giveaways = Column(Integer)
        takeaways = Column(Integer)
        faceoff_pct = Column(Float)

    class NhlGoalieGame(Base):
        __tablename__ = "nhl_goalie_games"
        game_id = Column(Integer, primary_key=True, autoincrement=False)
        player_id = Column(Integer, primary_key=True, autoincrement=False)
        date = Column(String, index=True)
        season = Column(Integer, index=True)
        team = Column(String, index=True)
        opponent = Column(String)
        home = Column(Integer)
        name_short = Column(String)
        toi = Column(Float)
        starter = Column(Integer)
        decision = Column(String)
        shots_against = Column(Integer)               # excludes empty-net shots
        saves = Column(Integer)
        goals_against = Column(Integer)
        ev_sa = Column(Integer)
        pp_sa = Column(Integer)
        sh_sa = Column(Integer)
        save_pct = Column(Float)

    class NhlPlayer(Base):
        __tablename__ = "nhl_players"
        id = Column(Integer, primary_key=True, autoincrement=False)
        name = Column(String)                         # full name, "Sebastian Aho"
        first_name = Column(String)
        last_name = Column(String)
        player_key = Column(String, index=True)       # src.books.schema.player_key(name)
        position = Column(String)
        team = Column(String)                         # last team seen in a boxscore
        source = Column(String)                       # stats / landing / boxscore
        updated_at = Column(String)

    class NhlTeam(Base):
        __tablename__ = "nhl_teams"
        abbrev = Column(String, primary_key=True)
        team_id = Column(Integer)
        common_name = Column(String)                  # "Maple Leafs"
        place_name = Column(String)                   # "Toronto"
        updated_at = Column(String)

    TABLES = {"games": NhlGame, "player_games": NhlPlayerGame, "goalie_games": NhlGoalieGame,
              "players": NhlPlayer, "teams": NhlTeam}
else:  # pragma: no cover
    TABLES = {}


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def _player_key(name: str) -> str:
    try:
        from src.books.schema import player_key
        return player_key(name)
    except Exception:  # noqa: BLE001 — the books layer is optional here
        return " ".join(str(name or "").lower().replace(".", "").split())


# ── engine ───────────────────────────────────────────────────────────────────
def init(url: str = None):
    """Bind the store to an engine and create its tables. Returns the engine
    or None (no SQLAlchemy / no database) — never raises."""
    global _engine, _Session, _own_engine
    if not _SA_OK:
        return None
    try:
        eng = None
        url = url or os.getenv("NHL_DB_URL") or None
        if not url:
            try:
                from src import database as _db
                if _db.is_ready():
                    eng = _db._engine
            except Exception:  # noqa: BLE001
                eng = None
            if eng is None and os.path.exists(LOCAL_DB_PATH):
                url = LOCAL_DB_URL
        if url:
            if url.startswith("sqlite"):
                kw = {"connect_args": {"check_same_thread": False}}
                if url in ("sqlite://", "sqlite:///:memory:"):
                    kw["poolclass"] = StaticPool
                else:
                    path = url.split("sqlite:///", 1)[-1]
                    d = os.path.dirname(path)
                    if d:
                        os.makedirs(d, exist_ok=True)
                eng = create_engine(url, **kw)
            else:
                eng = create_engine(url, pool_pre_ping=True, pool_recycle=300)
        if eng is None:
            return None
        Base.metadata.create_all(eng)   # CREATE TABLE IF NOT EXISTS — never drops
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
        log.exception("nhl store init failed: %s", exc)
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
        log.warning("nhl store upsert %s failed: %s", table, str(exc)[:200])
        return 0


# ── writers used by the backfill ─────────────────────────────────────────────
def save_stub(stub: dict) -> int:
    """Record a scheduled/finished game seen on the schedule (not yet done)."""
    if not stub or not stub.get("id"):
        return 0
    prev = game_state(stub["id"]) or {}
    row = {k: stub.get(k) for k in ("id", "season", "game_type", "date", "start_utc", "state", "home",
                                    "away", "neutral_site", "venue")}
    row["done"] = int(prev.get("done") or 0)
    row["attempts"] = int(prev.get("attempts") or 0)
    if prev.get("done"):
        return 0                       # a finished game is never rewritten from the schedule
    return upsert("games", [row])


def save_box(box: dict, stub: dict = None) -> dict:
    """Store one parsed boxscore (client.parse_boxscore): the game row, both
    teams, every skater and goalie appearance. Returns counts written."""
    g = dict((box or {}).get("game") or {})
    if not g.get("id"):
        return {}
    when = _now()
    st = stub or {}
    prev = game_state(g["id"]) or {}
    teams = [{"abbrev": t.get("abbrev"), "team_id": t.get("team_id"), "common_name": t.get("common_name"),
              "place_name": t.get("place_name") or None, "updated_at": when}
             for t in (st.get("home_team"), st.get("away_team")) if t and t.get("abbrev")]
    if not teams:
        teams = [{"abbrev": t.get("abbrev"), "team_id": t.get("team_id"), "common_name": t.get("common_name"),
                  "place_name": t.get("place_name") or None, "updated_at": when}
                 for t in box.get("teams") or [] if t.get("abbrev")]
    out = {"teams": upsert("teams", teams),
           "player_games": upsert("player_games", box.get("skaters") or []),
           "goalie_games": upsert("goalie_games", box.get("goalies") or [])}
    final = str(g.get("state") or "") in ("OFF", "FINAL")
    g.update(neutral_site=int(st.get("neutral_site") or prev.get("neutral_site") or 0),
             done=1 if (final and out["player_games"] > 0) else 0,
             attempts=int(prev.get("attempts") or 0) + 1, fetched_at=when)
    if not g.get("venue"):
        g["venue"] = st.get("venue") or prev.get("venue")
    out["games"] = upsert("games", [g])
    # a boxscore name for anyone the stats API has not named yet
    known = {p["id"] for p in rows("players", {"id": [r["player_id"] for r in
                                                      (box.get("skaters") or []) + (box.get("goalies") or [])]})}
    fresh = []
    for r in (box.get("skaters") or []) + (box.get("goalies") or []):
        if r["player_id"] not in known:
            fresh.append({"id": r["player_id"], "name": r.get("name_short"), "player_key": _player_key(r.get("name_short")),
                          "position": r.get("position") or "G", "team": r.get("team"), "source": "boxscore",
                          "updated_at": when})
            known.add(r["player_id"])
    out["players_new"] = upsert("players", fresh)
    return out


def save_names(entries: list, source: str = "stats") -> int:
    """Full names onto nhl_players. A boxscore placeholder ("J. Staal") is
    replaced; an existing full name is refreshed. The team column is set
    from the newest stored appearance, not the summary's "TOR,NYR" list."""
    if not entries:
        return 0
    when = _now()
    out = []
    for e in entries:
        if not e or not e.get("id") or not e.get("name"):
            continue
        name = str(e["name"]).strip()
        parts = name.split(" ", 1)
        out.append({"id": int(e["id"]), "name": name, "first_name": e.get("first_name") or parts[0],
                    "last_name": e.get("last_name") or (parts[1] if len(parts) > 1 else name),
                    "player_key": _player_key(name), "position": e.get("position"),
                    "team": latest_team(int(e["id"])) or e.get("team") or (str(e.get("teams") or "").split(",")[-1] or None),
                    "source": source, "updated_at": when})
    return upsert("players", out)


# ── readers ──────────────────────────────────────────────────────────────────
def _as_dict(obj) -> dict:
    return {c.key: getattr(obj, c.key) for c in inspect(obj).mapper.column_attrs}


def game_state(game_id) -> dict:
    if _Session is None or game_id is None:
        return None
    try:
        with _Session() as s:
            o = s.get(TABLES["games"], int(game_id))
            return _as_dict(o) if o else None
    except Exception:  # noqa: BLE001
        return None


def rows(table: str, where: dict = None, order_by=None, desc: bool = False, limit: int = None,
         since: str = None, until: str = None, date_col: str = "date") -> list:
    """Generic read: equality / IN filters, optional ISO `since` (>=) and
    `until` (<) on date_col, ordering by one column or a list of columns."""
    if _Session is None:
        return []
    cls = TABLES[table]
    try:
        q = select(cls.__table__)
        for k, v in (where or {}).items():
            col = getattr(cls, k)
            q = q.where(col.in_(list(v))) if isinstance(v, (list, tuple, set)) else q.where(col == v)
        if since:
            q = q.where(getattr(cls, date_col) >= since)
        if until:
            q = q.where(getattr(cls, date_col) < until)
        for ob in ([order_by] if isinstance(order_by, str) else (order_by or [])):
            col = getattr(cls, ob)
            q = q.order_by(col.desc() if desc else col.asc())
        if limit:
            q = q.limit(int(limit))
        with _Session() as s:
            return [dict(r) for r in s.execute(q).mappings().all()]
    except Exception as exc:  # noqa: BLE001
        log.warning("nhl store read %s failed: %s", table, str(exc)[:160])
        return []


def games(done_only: bool = True, game_types=(2,), since: str = None, until: str = None) -> list:
    """Game rows, oldest first (date, then start time, then id)."""
    where = {}
    if done_only:
        where["done"] = 1
    if game_types:
        where["game_type"] = list(game_types)
    return rows("games", where, order_by=["date", "start_utc", "id"], since=since, until=until)


def player_rows(player_id: int, limit: int = None) -> list:
    """One skater's appearances, newest first."""
    return rows("player_games", {"player_id": int(player_id)}, order_by=["date", "game_id"], desc=True, limit=limit)


def goalie_rows(player_id: int, limit: int = None) -> list:
    return rows("goalie_games", {"player_id": int(player_id)}, order_by=["date", "game_id"], desc=True, limit=limit)


def all_player_games(since: str = None, until: str = None) -> list:
    return rows("player_games", order_by=["date", "game_id"], since=since, until=until)


def all_goalie_games(since: str = None, until: str = None) -> list:
    return rows("goalie_games", order_by=["date", "game_id"], since=since, until=until)


def latest_team(player_id: int):
    for table in ("player_games", "goalie_games"):
        r = rows(table, {"player_id": int(player_id)}, order_by=["date", "game_id"], desc=True, limit=1)
        if r:
            return r[0].get("team")
    return None


def players() -> list:
    return rows("players")


def teams() -> dict:
    return {t["abbrev"]: t for t in rows("teams")}


def unnamed_player_ids() -> list:
    """Ids still carrying a boxscore placeholder name."""
    return [p["id"] for p in rows("players", {"source": "boxscore"})]


def stamp() -> tuple:
    """(finished games, newest finished date) — what a cached reader keys on."""
    if _Session is None:
        return (0, None)
    try:
        cls = TABLES["games"]
        with _Session() as s:
            n, d = s.execute(select(func.count(), func.max(cls.date)).where(cls.done == 1)).one()
        return (int(n or 0), d)
    except Exception:  # noqa: BLE001
        return (0, None)


def counts() -> dict:
    if _Session is None:
        return {}
    out = {}
    try:
        with _Session() as s:
            for name, cls in TABLES.items():
                out[name] = s.execute(select(func.count()).select_from(cls)).scalar() or 0
    except Exception as exc:  # noqa: BLE001
        log.warning("nhl store counts failed: %s", str(exc)[:160])
    return out
