"""
NCAAF corpus — SQLAlchemy tables on their OWN metadata (copied from
ncaab/store.py, itself from esports/cs2/store.py).

SEPARATE TABLES, SAME DATABASE — the nba_picks / nfl_picks rule. Every table
here is ncaaf_*; nothing is a `sport` column on a shared table, so no NFL or
other query can ever pool a college row (NORTH_STAR rule 3).

OWN METADATA, NOT database.Base. src/database.py is not edited: the tables are
created by `init()` with a separate `Base.metadata.create_all` against
whichever engine it is given —
    init("sqlite:///path.sqlite")   a local file (backfill, backtest)
    init("sqlite://")               in-memory (tests)
    init()                          NCAAF_DB_URL if set, else the local file
                                    ncaaf/_data/ncaaf.sqlite when it exists,
                                    else the backend's own engine once
                                    database.init_db() ran
create_all is CREATE TABLE IF NOT EXISTS — it never drops or alters data.

IDEMPOTENT. Every write is an upsert on the natural key, so re-running a
backfill over the same dates rewrites the same rows and adds none:
    ncaaf_dates          Eastern date 'YYYY-MM-DD' (what was scanned, and
                         whether every final game of it is stored)
    ncaaf_games          ESPN event id (status, scores, venue flags, both
                         conference ids AS OF THAT SEASON and fbs_game, and the
                         game's pre-game spread / total)
    ncaaf_team_games     (event id, team id)   team box totals
    ncaaf_player_games   (event id, athlete id)  one player's merged box line
    ncaaf_players        ESPN athlete id (a transfer keeps his id)
    ncaaf_teams          ESPN team id (newest conference seen)
The upsert is the dialect's own ON CONFLICT DO UPDATE (SQLite, Postgres).
Only the columns a caller supplies are updated, so a summary (which carries
no conference ids) can never clear the FBS flag the scoreboard wrote, and a
summary without a line never clears one.

DEGRADES, NEVER RAISES into a caller (Rule 2): with no engine every reader
returns an empty result and every writer returns 0.
"""
from __future__ import annotations

import datetime as _dt
import logging
import os

log = logging.getLogger("baseline.ncaaf.store")

SPORT = "ncaaf"
_HERE = os.path.dirname(os.path.abspath(__file__))
LOCAL_DB = os.path.join(_HERE, "_data", "ncaaf.sqlite")

_engine = None
_Session = None
_own_engine = False

try:
    from sqlalchemy import (Column, Float, Integer, String, create_engine, func, inspect, select)
    from sqlalchemy.orm import declarative_base, sessionmaker
    from sqlalchemy.pool import StaticPool
    Base = declarative_base()
    _SA_OK = True
except Exception:  # noqa: BLE001
    _SA_OK = False
    Base = object  # type: ignore


if _SA_OK:
    class NcaafDate(Base):
        __tablename__ = "ncaaf_dates"
        date = Column(String, primary_key=True)          # Eastern date, 'YYYY-MM-DD'
        season = Column(Integer, index=True)
        n_events = Column(Integer, default=0)
        n_final = Column(Integer, default=0)
        n_done = Column(Integer, default=0)
        complete = Column(Integer, default=0)            # 1 = every final game's box is stored
        scanned_at = Column(String)

    class NcaafGame(Base):
        __tablename__ = "ncaaf_games"
        id = Column(Integer, primary_key=True, autoincrement=False)   # ESPN event id
        date = Column(String, index=True)                # kick-off, ISO UTC
        et_date = Column(String, index=True)             # Eastern date
        season = Column(Integer, index=True)             # 2025 = the 2025 season (Aug 2025 - Jan 2026)
        season_type = Column(Integer)                    # 2 regular, 3 postseason
        week = Column(Integer)
        status = Column(String)
        completed = Column(Integer, default=0)
        neutral = Column(Integer, default=0)
        conference_game = Column(Integer, default=0)
        home_id = Column(Integer, index=True)
        away_id = Column(Integer, index=True)
        home_conf = Column(Integer)                      # conference ids as of that season (scoreboard)
        away_conf = Column(Integer)
        fbs_game = Column(Integer, default=0)            # 1 = both sides in an FBS conference that season
        home_score = Column(Integer)
        away_score = Column(Integer)
        periods = Column(Integer)                        # 4 = regulation, 5+ = overtime
        spread_home = Column(Float)                      # pre-game; negative = home favoured
        total = Column(Float)
        odds_provider = Column(String)
        odds_source = Column(String)                     # pickcenter / scoreboard / core
        home_ml = Column(Integer)
        away_ml = Column(Integer)
        done = Column(Integer, default=0)                # 1 = box score stored
        attempts = Column(Integer, default=0)
        fetched_at = Column(String)

    class NcaafTeamGame(Base):
        __tablename__ = "ncaaf_team_games"
        game_id = Column(Integer, primary_key=True, autoincrement=False)
        team_id = Column(Integer, primary_key=True, autoincrement=False)
        opponent_id = Column(Integer, index=True)
        home = Column(Integer)
        neutral = Column(Integer)
        season = Column(Integer, index=True)
        et_date = Column(String, index=True)
        won = Column(Integer)
        pts = Column(Integer)
        opp_pts = Column(Integer)
        plays = Column(Integer)                          # pass attempts + rushes (NCAA: sacks are rushes)
        first_downs = Column(Integer)
        total_yds = Column(Integer)
        pass_yds = Column(Integer)                       # gross = net in NCAA (sack yards are rushing)
        pass_cmp = Column(Integer)
        pass_att = Column(Integer)
        rush_yds = Column(Integer)                       # net of sack yardage
        rush_att = Column(Integer)
        turnovers = Column(Integer)
        third_conv = Column(Integer)
        third_att = Column(Integer)
        pen = Column(Integer)
        pen_yds = Column(Integer)
        top_sec = Column(Integer)                        # time of possession, seconds

    class NcaafPlayerGame(Base):
        __tablename__ = "ncaaf_player_games"
        game_id = Column(Integer, primary_key=True, autoincrement=False)
        athlete_id = Column(Integer, primary_key=True, autoincrement=False)
        team_id = Column(Integer, index=True)
        opponent_id = Column(Integer)
        season = Column(Integer, index=True)
        et_date = Column(String, index=True)
        date = Column(String)
        name = Column(String)
        jersey = Column(String)
        home = Column(Integer)
        cats = Column(String)                            # box categories he appeared in (P R C F D I K U X Y)
        pass_cmp = Column(Integer)
        pass_att = Column(Integer)
        pass_yds = Column(Integer)
        pass_td = Column(Integer)
        pass_int = Column(Integer)
        rush_att = Column(Integer)
        rush_yds = Column(Integer)
        rush_td = Column(Integer)
        rush_long = Column(Integer)
        rec = Column(Integer)
        rec_yds = Column(Integer)
        rec_td = Column(Integer)
        rec_long = Column(Integer)
        fum_lost = Column(Integer)

    class NcaafPlayer(Base):
        __tablename__ = "ncaaf_players"
        id = Column(Integer, primary_key=True, autoincrement=False)   # ESPN athlete id
        name = Column(String)
        player_key = Column(String, index=True)          # src.books.schema.player_key(name)
        team_id = Column(Integer, index=True)            # his team in the newest stored game
        jersey = Column(String)
        last_date = Column(String)
        updated_at = Column(String)

    class NcaafTeam(Base):
        __tablename__ = "ncaaf_teams"
        id = Column(Integer, primary_key=True, autoincrement=False)   # ESPN team id
        abbreviation = Column(String, index=True)
        display_name = Column(String)
        short_name = Column(String)
        location = Column(String)
        nickname = Column(String)
        conference_id = Column(Integer)                  # the newest scoreboard's
        updated_at = Column(String)

    TABLES = {"dates": NcaafDate, "games": NcaafGame, "team_games": NcaafTeamGame,
              "player_games": NcaafPlayerGame, "players": NcaafPlayer, "teams": NcaafTeam}
else:  # pragma: no cover
    TABLES = {}


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


# ── engine ───────────────────────────────────────────────────────────────────
def init(url: str = None):
    """Bind the store to an engine and create its tables. Returns the engine
    or None — never raises."""
    global _engine, _Session, _own_engine
    if not _SA_OK:
        return None
    try:
        eng = None
        url = url or os.getenv("NCAAF_DB_URL") or None
        if not url and os.path.exists(LOCAL_DB):
            url = "sqlite:///" + LOCAL_DB.replace("\\", "/")
        if url:
            if url.startswith("sqlite"):
                kw = {"connect_args": {"check_same_thread": False, "timeout": 60}}
                if url in ("sqlite://", "sqlite:///:memory:"):
                    kw["poolclass"] = StaticPool
                else:
                    path = url.split("sqlite:///", 1)[-1]
                    d = os.path.dirname(path)
                    if d and not os.path.isdir(d):
                        os.makedirs(d, exist_ok=True)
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
        log.exception("ncaaf store init failed: %s", exc)
        return None


def ready() -> bool:
    return _Session is not None


def _cols(cls) -> list:
    return [c.key for c in inspect(cls).mapper.column_attrs]


def _pk(cls) -> list:
    return [c.name for c in cls.__table__.primary_key.columns]


def upsert(table: str, rows: list, chunk: int = 300) -> int:
    """Upsert rows (dicts) into one table on its primary key; only the
    columns present in a row are written. Returns rows written."""
    if not rows or _Session is None:
        return 0
    cls = TABLES[table]
    keep = set(_cols(cls))
    pk = _pk(cls)
    groups = {}
    for r in rows:
        if not r:
            continue
        d = {k: v for k, v in r.items() if k in keep}
        if any(d.get(k) is None for k in pk):
            continue
        groups.setdefault(frozenset(d), []).append(d)
    n = 0
    try:
        dialect = _engine.dialect.name if _engine is not None else ""
        if dialect in ("sqlite", "postgresql"):
            if dialect == "sqlite":
                from sqlalchemy.dialects.sqlite import insert as _ins
            else:
                from sqlalchemy.dialects.postgresql import insert as _ins
            with _engine.begin() as conn:
                for keys, grp in groups.items():
                    upd = [k for k in keys if k not in pk]
                    for i in range(0, len(grp), chunk):
                        part = grp[i:i + chunk]
                        stmt = _ins(cls.__table__).values(part)
                        if upd:
                            stmt = stmt.on_conflict_do_update(
                                index_elements=pk, set_={k: stmt.excluded[k] for k in upd})
                        else:
                            stmt = stmt.on_conflict_do_nothing(index_elements=pk)
                        conn.execute(stmt)
                        n += len(part)
            return n
        with _Session() as s:                      # any other dialect: merge per row
            for grp in groups.values():
                for d in grp:
                    s.merge(cls(**d))
                    n += 1
            s.commit()
        return n
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("ncaaf store upsert %s failed: %s", table, str(exc)[:240])
        return 0


# ── writers used by the backfill ─────────────────────────────────────────────
_LINE_COLS = ("spread_home", "total", "odds_provider", "home_ml", "away_ml", "odds_source")


def save_scoreboard(date: str, events: list) -> dict:
    """Store one date's scoreboard: the games (status, scores, venue, both
    conference ids, fbs_game, any odds the board carries) and the teams. A
    game whose box is stored keeps done=1 (done is not written here)."""
    when = _now()
    teams, games = {}, []
    for e in events or []:
        for t in e.get("teams") or []:
            if t.get("id") is not None:
                teams[t["id"]] = {**t, "updated_at": when}
        g = {k: v for k, v in e.items() if k != "teams"}
        if g.get("total") is not None or g.get("spread_home") is not None:
            g["odds_source"] = "scoreboard"
        # the board's odds only when it has them: never clear a summary's line
        for k in _LINE_COLS:
            if g.get(k) is None:
                g.pop(k, None)
        g["fetched_at"] = when
        games.append(g)
    return {"teams": upsert("teams", list(teams.values())), "games": upsert("games", games)}


def save_game(parsed: dict, attempts: int = 1, odds_source: str = None) -> dict:
    """Store one parsed summary: the game (with its line), team totals,
    player lines and the players. Marks the game done when both sides have a
    box. Never writes conference ids / fbs_game (the scoreboard's), and never
    clears a stored line with a missing one."""
    when = _now()
    g = dict(parsed.get("game") or {})
    tg = parsed.get("team_games") or []
    pg = parsed.get("player_games") or []
    if not g.get("id"):
        return {}
    for k in ("home_conf", "away_conf", "fbs_game"):
        g.pop(k, None)
    if g.get("spread_home") is None and g.get("total") is None:
        for k in _LINE_COLS:
            g.pop(k, None)
    elif odds_source:
        g["odds_source"] = odds_source
    teams = []
    for t in parsed.get("teams") or []:
        if t.get("id") is None:
            continue
        # a summary's team object has no conference: never write one from it
        teams.append({k: v for k, v in t.items() if k != "conference_id"} | {"updated_at": when})
    players = {}
    for r in pg:
        aid = r.get("athlete_id")
        if aid is None:
            continue
        prev = players.get(aid)
        if prev is None or (r.get("date") or "") >= (prev.get("last_date") or ""):
            players[aid] = {"id": aid, "name": r.get("name"), "player_key": _pkey(r.get("name")),
                            "team_id": r.get("team_id"), "jersey": r.get("jersey"),
                            "last_date": r.get("date"), "updated_at": when}
    newer = []
    if players:
        old = {p["id"]: p for p in rows("players", {"id": list(players)})}
        for aid, p in players.items():
            o = old.get(aid)
            if o is None or (p.get("last_date") or "") >= (o.get("last_date") or ""):
                newer.append(p)
    sides = {r.get("team_id") for r in pg if r.get("team_id") is not None}
    g.update(done=1 if (len(tg) >= 2 and len(sides) >= 2) else 0, attempts=attempts, fetched_at=when)
    return {
        "teams": upsert("teams", teams),
        "games": upsert("games", [g]),
        "team_games": upsert("team_games", tg),
        "player_games": upsert("player_games", pg),
        "players": upsert("players", newer),
    }


def save_line(game_id: int, odds: dict, source: str) -> int:
    """Store a line found after the summary (the core API's 2025 lines)."""
    if not odds or (odds.get("spread_home") is None and odds.get("total") is None):
        return 0
    return upsert("games", [{"id": game_id, "spread_home": odds.get("spread_home"), "total": odds.get("total"),
                             "odds_provider": odds.get("provider"), "home_ml": odds.get("home_ml"),
                             "away_ml": odds.get("away_ml"), "odds_source": source}])


def mark_attempt(game_id: int, attempts: int) -> int:
    return upsert("games", [{"id": game_id, "attempts": attempts, "fetched_at": _now()}])


def save_date(date: str, season: int, n_events: int, n_final: int, n_done: int, complete: bool) -> int:
    return upsert("dates", [{"date": date, "season": season, "n_events": n_events, "n_final": n_final,
                             "n_done": n_done, "complete": 1 if complete else 0, "scanned_at": _now()}])


def _pkey(name) -> str:
    try:
        from src.books.schema import player_key
        return player_key(name)
    except Exception:  # noqa: BLE001 — the books layer is the key's home; a bare fold otherwise
        return " ".join(str(name or "").lower().replace(".", "").split())


# ── readers ──────────────────────────────────────────────────────────────────
def rows(table: str, where: dict = None, order_by: str = None, desc: bool = False,
         limit: int = None, since: str = None, date_col: str = None, columns: list = None) -> list:
    """Generic read as plain dicts: equality / IN filters, optional `since`
    (>=) on date_col. Core select, not the ORM."""
    if _Session is None:
        return []
    cls = TABLES[table]
    try:
        tbl = cls.__table__
        cols = [tbl.c[c] for c in columns] if columns else [tbl]
        q = select(*cols)
        for k, v in (where or {}).items():
            col = tbl.c[k]
            if isinstance(v, (list, tuple, set)):
                v = list(v)
                if not v:
                    return []
                q = q.where(col.in_(v))
            else:
                q = q.where(col == v)
        if since and date_col:
            q = q.where(tbl.c[date_col] >= since)
        if order_by:
            q = q.order_by(tbl.c[order_by].desc() if desc else tbl.c[order_by].asc())
        if limit:
            q = q.limit(int(limit))
        with _engine.connect() as conn:
            return [dict(r) for r in conn.execute(q).mappings().all()]
    except Exception as exc:  # noqa: BLE001
        log.warning("ncaaf store read %s failed: %s", table, str(exc)[:160])
        return []


def dates_state() -> dict:
    return {r["date"]: r for r in rows("dates")}


def game_states(ids) -> dict:
    """{event id: {done, attempts, status, total, spread_home}} for the ids given."""
    ids = [int(i) for i in ids or [] if i is not None]
    out = {}
    for i in range(0, len(ids), 500):
        for r in rows("games", {"id": ids[i:i + 500]},
                      columns=["id", "done", "attempts", "status", "total", "spread_home"]):
            out[r["id"]] = r
    return out


def load_corpus(seasons=None, before: str = None) -> dict:
    """Everything the model reads, as plain dicts: {games, team_games,
    player_games, teams, players}. `seasons` limits to those season years;
    `before` keeps Eastern dates strictly earlier."""
    where = {"season": list(seasons)} if seasons else None
    out = {"games": rows("games", where), "team_games": rows("team_games", where),
           "player_games": rows("player_games", where), "teams": rows("teams"),
           "players": rows("players")}
    if before:
        for k in ("games", "team_games", "player_games"):
            out[k] = [r for r in out[k] if (r.get("et_date") or "") < before]
    return out


def games_on(et_date: str) -> list:
    """Every stored game of one Eastern date (any status) — price_board reads
    the day's spread and total from these."""
    return rows("games", {"et_date": et_date})


def teams() -> dict:
    return {t["id"]: t for t in rows("teams")}


def players() -> list:
    return rows("players")


def counts() -> dict:
    if _Session is None:
        return {}
    out = {}
    try:
        with _engine.connect() as conn:
            for name, cls in TABLES.items():
                out[name] = conn.execute(select(func.count()).select_from(cls.__table__)).scalar() or 0
    except Exception as exc:  # noqa: BLE001
        log.warning("ncaaf store counts failed: %s", str(exc)[:160])
    return out


def newest_final_date():
    """The Eastern date of the newest game with its box score stored, or None
    (what model.ready() keys on)."""
    if _Session is None:
        return None
    try:
        cls = TABLES["games"]
        with _engine.connect() as conn:
            return conn.execute(select(func.max(cls.__table__.c.et_date)).where(cls.__table__.c.done == 1)).scalar()
    except Exception as exc:  # noqa: BLE001
        log.warning("ncaaf newest_final_date failed: %s", str(exc)[:160])
        return None
