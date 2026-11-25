"""
Dota 2 corpus + shadow log — SQLAlchemy tables on their OWN metadata (a copy
of esports/cs2/store.py; docs/models/INTERFACE.md).

SEPARATE TABLES, SAME DATABASE. Every table here is dota2_*; nothing is a
`sport` column on a shared table, so no other sport's query can pool a Dota 2
row (NORTH_STAR rule 3). The shadow log also carries sport="dota2" on every
row.

OWN METADATA, NOT database.Base:
    init("sqlite:///path.sqlite")   a local file (backfill, backtest)
    init("sqlite://")               in-memory (tests)
    init()                          ESPORTS_DB_URL if set, else the backend's
                                    own engine once database.init_db() ran
create_all is CREATE TABLE IF NOT EXISTS — it never drops or alters data.

NAMING. OpenDota calls one game a "match"; a book's line is per SERIES. Here:
    dota2_series         one series (BO1/BO2/BO3/BO5), OpenDota series_id
    dota2_games          one game = one map, OpenDota match_id
    dota2_player_games   one player in one game, (match_id, account_id)
    dota2_players        OpenDota account_id, pro name (notable_players)
    dota2_teams          OpenDota team_id
    dota2_leagues        OpenDota leagueid, with its tier and a junk flag
    dota2_shadow         autoincrement, unique on
                         (slate_date, book, player_key, market, line, model_version)

IDEMPOTENT: every write is a merge on the primary key. DEGRADES, NEVER RAISES
into a caller (rule 2): with no engine every reader returns an empty result
and every writer returns 0.
"""
from __future__ import annotations

import datetime as _dt
import json as _json
import logging
import os
from collections import defaultdict

log = logging.getLogger("baseline.esports.dota2.store")

SPORT = "dota2"

_engine = None
_Session = None
_own_engine = False

try:
    from sqlalchemy import (BigInteger, Column, Float, Integer, String, Text, UniqueConstraint,
                            create_engine, func, inspect, select, text)
    from sqlalchemy.orm import declarative_base, sessionmaker
    from sqlalchemy.pool import StaticPool
    Base = declarative_base()
    _SA_OK = True
except Exception:  # noqa: BLE001
    _SA_OK = False
    Base = object  # type: ignore


if _SA_OK:
    class Dota2League(Base):
        __tablename__ = "dota2_leagues"
        id = Column(Integer, primary_key=True, autoincrement=False)    # OpenDota leagueid
        name = Column(String)
        tier = Column(String, index=True)            # premium / professional / excluded
        junk = Column(Integer, default=0)            # 1 = streamer show / in-house (never modelled)
        games = Column(Integer, default=0)
        series = Column(Integer, default=0)
        updated_at = Column(String)

    class Dota2Team(Base):
        __tablename__ = "dota2_teams"
        id = Column(Integer, primary_key=True, autoincrement=False)    # OpenDota team_id
        name = Column(String, index=True)
        tag = Column(String)
        updated_at = Column(String)

    class Dota2Series(Base):
        __tablename__ = "dota2_series"
        id = Column(Integer, primary_key=True, autoincrement=False)    # OpenDota series_id
        series_type = Column(Integer)                # 0 BO1, 1 BO3, 2 BO5, 3 BO2
        leagueid = Column(Integer, index=True)
        tier = Column(String)
        team1_id = Column(Integer, index=True)       # the radiant side of game 1
        team2_id = Column(Integer, index=True)
        start = Column(String, index=True)           # game 1 start, ISO UTC
        start_time = Column(Integer)
        games = Column(Integer)                      # games stored
        team1_wins = Column(Integer)
        team2_wins = Column(Integer)
        complete = Column(Integer, default=0)        # 1 = the stored games make a finished series
        max_gap_min = Column(Float)                  # longest break between stored games (a gap
                                                     # over GAP_SUSPECT_MIN suggests a missing game)
        updated_at = Column(String)

    class Dota2Game(Base):
        __tablename__ = "dota2_games"
        id = Column(BigInteger, primary_key=True, autoincrement=False)    # OpenDota match_id (~8.6e9: past int4)
        series_id = Column(Integer, index=True)
        series_type = Column(Integer)
        game_number = Column(Integer)                # 1 = map 1 of the series (store.rebuild_series)
        start_time = Column(Integer, index=True)     # epoch seconds
        start = Column(String, index=True)           # ISO UTC
        duration = Column(Integer)                   # seconds
        radiant_win = Column(Integer)
        radiant_team_id = Column(Integer, index=True)
        dire_team_id = Column(Integer, index=True)
        radiant_score = Column(Integer)              # team kills
        dire_score = Column(Integer)
        leagueid = Column(Integer, index=True)
        tier = Column(String)
        players_loaded = Column(Integer, default=0)  # 1 = the ten player rows are stored
        attempts = Column(Integer, default=0)
        fetched_at = Column(String)

    class Dota2PlayerGame(Base):
        __tablename__ = "dota2_player_games"
        match_id = Column(BigInteger, primary_key=True, autoincrement=False)
        account_id = Column(BigInteger, primary_key=True, autoincrement=False)
        series_id = Column(Integer, index=True)
        game_number = Column(Integer)
        start_time = Column(Integer, index=True)
        date = Column(String, index=True)            # game start, ISO UTC
        leagueid = Column(Integer)
        tier = Column(String)
        team_id = Column(Integer, index=True)
        opponent_id = Column(Integer, index=True)
        player_slot = Column(Integer)
        is_radiant = Column(Integer)
        won = Column(Integer)
        duration = Column(Integer)                   # seconds
        kills = Column(Integer)
        deaths = Column(Integer)
        assists = Column(Integer)
        hero_id = Column(Integer)
        gpm = Column(Integer)
        xpm = Column(Integer)
        net_worth = Column(Integer)
        last_hits = Column(Integer)
        lane = Column(Integer)
        lane_role = Column(Integer)                  # 1 safe, 2 mid, 3 off, 4 jungle (parsed games only)
        is_roaming = Column(Integer)
        farm_rank = Column(Integer)                  # 1-5 within his team by GPM (farm priority)
        pos_game = Column(Integer)                   # position 1-5 in this game (stats.game_positions)
        team_kills = Column(Integer)
        opp_kills = Column(Integer)

    class Dota2Player(Base):
        __tablename__ = "dota2_players"
        id = Column(BigInteger, primary_key=True, autoincrement=False)    # OpenDota account_id
        name = Column(String, index=True)
        team_id = Column(Integer, index=True)
        team_name = Column(String)
        team_tag = Column(String)
        fantasy_role = Column(Integer)
        is_pro = Column(Integer)
        updated_at = Column(String)

    class Dota2Shadow(Base):
        """Projections logged in SHADOW. Never posted (NORTH_STAR rule 4)."""
        __tablename__ = "dota2_shadow"
        __table_args__ = (UniqueConstraint("slate_date", "book", "player_key", "market", "line",
                                           "model_version", name="uq_dota2_shadow"),)
        id = Column(Integer, primary_key=True, autoincrement=True)
        sport = Column(String, default=SPORT, nullable=False)
        created_at = Column(String)
        slate_date = Column(String, index=True)
        book = Column(String)
        player = Column(String)
        player_key = Column(String, index=True)
        player_id = Column(BigInteger)
        team = Column(String)
        opponent = Column(String)
        series_id = Column(Integer)
        start = Column(String)
        market = Column(String)                      # kills_m12 / kills_m3 / assists_m12 / deaths_m12
        line = Column(Float)
        mean = Column(Float)
        p_over = Column(Float)
        p_under = Column(Float)
        p_push = Column(Float)
        lean = Column(String)
        model_version = Column(String)
        inputs = Column(Text)
        result = Column(String, default="PENDING")   # W / L / PUSH / VOID
        actual = Column(Float)
        graded_at = Column(String)

    TABLES = {"leagues": Dota2League, "teams": Dota2Team, "series": Dota2Series, "games": Dota2Game,
              "player_games": Dota2PlayerGame, "players": Dota2Player, "shadow": Dota2Shadow}
else:  # pragma: no cover
    TABLES = {}

GAP_SUSPECT_MIN = 75.0     # breaks between games: median 30 min, 99th pct 61 (11/24 probe)


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


# ── engine ───────────────────────────────────────────────────────────────────
# OpenDota match ids (~8.6e9) overflow Postgres int4. The first production
# deploy (11/24, 16:33) created these tables with INTEGER ids and every game
# insert failed ("integer out of range" surfacing as an autoflush error); SQLite,
# where the backtest ran, has 64-bit integers. create_all never alters an
# existing column, so on Postgres the id columns are widened here: ALTER ...
# TYPE BIGINT is lossless and a no-op once applied (checked first).
_WIDE = (("dota2_games", "id"), ("dota2_player_games", "match_id"), ("dota2_player_games", "account_id"),
         ("dota2_players", "id"), ("dota2_shadow", "player_id"))


def _widen_ids(eng) -> None:
    try:
        if eng.dialect.name != "postgresql":
            return
        from sqlalchemy import text
        with eng.begin() as conn:
            for table, col in _WIDE:
                kind = conn.execute(text("SELECT data_type FROM information_schema.columns "
                                         "WHERE table_name = :t AND column_name = :c"),
                                    {"t": table, "c": col}).scalar()
                if kind and kind != "bigint":
                    conn.execute(text(f'ALTER TABLE "{table}" ALTER COLUMN "{col}" TYPE BIGINT'))
                    log.warning("dota2 store: widened %s.%s to BIGINT", table, col)
    except Exception as exc:  # noqa: BLE001 — rule 2: inserts will say why if this failed
        log.warning("dota2 store: id widening failed: %s", str(exc)[:200])


def init(url: str = None):
    """Bind the store to an engine and create its tables. Returns the engine
    or None — never raises."""
    global _engine, _Session, _own_engine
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
        Base.metadata.create_all(eng)
        _widen_ids(eng)
        if _engine is not None and _engine is not eng and _own_engine:
            try:
                _engine.dispose()
            except Exception:  # noqa: BLE001
                pass
        _own_engine = bool(url)
        _engine = eng
        _Session = sessionmaker(bind=eng, expire_on_commit=False)
        return eng
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.exception("dota2 store init failed: %s", exc)
        return None


def ready() -> bool:
    return _Session is not None


def _cols(cls) -> set:
    return {c.key for c in inspect(cls).mapper.column_attrs}


def upsert(table: str, rows: list) -> int:
    """Merge rows (dicts) into one table on its primary key. Columns a row
    does not carry keep their stored value. Returns rows written."""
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
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.warning("dota2 store upsert %s failed: %s", table, str(exc)[:200])
        return 0


# ── derived columns ──────────────────────────────────────────────────────────
def game_positions(team_rows: list) -> dict:
    """{account_id: (farm_rank, position)} for ONE team in ONE game.

    Farm priority = the order of GPM (net worth, then last hits, break ties):
    the three highest are the cores, the two lowest the supports. Lanes (only
    on parsed games) split the cores — mid (lane_role 2) is position 2, the
    safe-lane core 1, the offlane core 3 — and the supports — offlane support
    4, safe-lane (hard) support 5. Without lane data the farm order stands in:
    1, 2, 3 for the cores by GPM and 4, 5 for the supports."""
    rr = [r for r in team_rows if r.get("account_id") is not None]
    order = sorted(rr, key=lambda r: (-(r.get("gpm") or 0), -(r.get("net_worth") or 0),
                                      -(r.get("last_hits") or 0), r.get("player_slot") or 0))
    out = {}
    cores, sups = order[:3], order[3:5]
    for i, r in enumerate(order):
        out[r["account_id"]] = [i + 1, i + 1]
    lanes = {r["account_id"]: r.get("lane_role") for r in order}
    mids = [r for r in cores if lanes[r["account_id"]] == 2]
    if len(cores) == 3 and len(mids) == 1:
        rest = [r for r in cores if r is not mids[0]]
        safe = [r for r in rest if lanes[r["account_id"]] == 1]
        off = [r for r in rest if lanes[r["account_id"]] == 3]
        out[mids[0]["account_id"]][1] = 2
        if len(safe) == 1 and len(off) == 1:
            out[safe[0]["account_id"]][1] = 1
            out[off[0]["account_id"]][1] = 3
        else:                                          # lanes ambiguous: higher farm = position 1
            out[rest[0]["account_id"]][1] = 1
            out[rest[1]["account_id"]][1] = 3
    if len(sups) == 2:
        l0, l1 = lanes[sups[0]["account_id"]], lanes[sups[1]["account_id"]]
        if l0 == 1 and l1 == 3:
            out[sups[0]["account_id"]][1], out[sups[1]["account_id"]][1] = 5, 4
        elif l0 == 3 and l1 == 1:
            out[sups[0]["account_id"]][1], out[sups[1]["account_id"]][1] = 4, 5
    return {k: (v[0], v[1]) for k, v in out.items()}


def player_game_rows(game: dict, players: list) -> list:
    """The stored rows for one game's players: team, opponent, result, farm
    rank, position, team kills — everything derived from the game itself."""
    rad, dire = game.get("radiant_team_id"), game.get("dire_team_id")
    rw = game.get("radiant_win")
    sides = defaultdict(list)
    for p in players:
        sides[1 if p.get("is_radiant") else 0].append(p)
    pos = {}
    for side_rows in sides.values():
        pos.update(game_positions(side_rows))
    out = []
    for p in players:
        if p.get("account_id") is None:
            continue
        radiant = bool(p.get("is_radiant"))
        won = None if rw is None else (1 if bool(rw) == radiant else 0)
        fr, ps = pos.get(p["account_id"], (None, None))
        out.append({
            "match_id": game.get("id"), "account_id": p["account_id"], "series_id": game.get("series_id"),
            "game_number": game.get("game_number"), "start_time": game.get("start_time"),
            "date": game.get("start"), "leagueid": game.get("leagueid"), "tier": game.get("tier"),
            "team_id": rad if radiant else dire, "opponent_id": dire if radiant else rad,
            "player_slot": p.get("player_slot"), "is_radiant": 1 if radiant else 0, "won": won,
            "duration": game.get("duration"),
            **{k: p.get(k) for k in ("kills", "deaths", "assists", "hero_id", "gpm", "xpm", "net_worth",
                                     "last_hits", "lane", "lane_role", "is_roaming")},
            "farm_rank": fr, "pos_game": ps,
            "team_kills": game.get("radiant_score") if radiant else game.get("dire_score"),
            "opp_kills": game.get("dire_score") if radiant else game.get("radiant_score"),
        })
    return out


def is_junk_league(name: str, games: int, series: int) -> bool:
    """Streamer shows and in-house leagues are not pro Dota: never in a
    history, a rating or a backtest row. In-house leagues file dozens of
    games under one series id (11/24: '护鼠宝' 94 games in 2 series)."""
    n = (name or "").lower()
    if "streamer" in n or "showmatch" in n or "all-star" in n or "all star" in n:
        return True
    if games and games >= 10 and series is not None and series * 5 <= games:
        return True
    return False


def series_state(games: list) -> dict:
    """Game numbers and completeness for one series' stored games."""
    gs = sorted([g for g in games if g.get("start_time") is not None], key=lambda g: g["start_time"])
    if not gs:
        return {}
    st = gs[0].get("series_type")
    t1, t2 = gs[0].get("radiant_team_id"), gs[0].get("dire_team_id")
    wins = {t1: 0, t2: 0}
    same_teams = True
    for g in gs:
        if {g.get("radiant_team_id"), g.get("dire_team_id")} != {t1, t2}:
            same_teams = False
            continue
        if g.get("radiant_win") is None:
            continue
        w = g.get("radiant_team_id") if g.get("radiant_win") else g.get("dire_team_id")
        wins[w] = wins.get(w, 0) + 1
    gaps = [(b["start_time"] - a["start_time"] - (a.get("duration") or 0)) / 60.0 for a, b in zip(gs, gs[1:])]
    w1, w2 = wins.get(t1, 0), wins.get(t2, 0)
    n = len(gs)
    need = {0: 1, 1: 2, 2: 3, 3: None}.get(st)
    if st == 3:                                             # BO2: two games, any score
        complete = n == 2 and w1 + w2 == 2
    elif need is None:
        complete = False
    else:
        complete = max(w1, w2) == need and w1 + w2 == n
        if complete and st == 1 and n == 3:                 # BO3 2-1: games 1-2 must split 1-1
            first2 = [g.get("radiant_team_id") if g.get("radiant_win") else g.get("dire_team_id") for g in gs[:2]]
            complete = first2[0] != first2[1]
    complete = bool(complete and same_teams and None not in (t1, t2)
                    and all(gp <= GAP_SUSPECT_MIN for gp in gaps))
    return {"series_type": st, "team1_id": t1, "team2_id": t2, "start_time": gs[0]["start_time"],
            "start": gs[0].get("start"), "games": n, "team1_wins": w1, "team2_wins": w2,
            "complete": 1 if complete else 0, "max_gap_min": round(max(gaps), 1) if gaps else None,
            "numbers": {g["id"]: i + 1 for i, g in enumerate(gs)},
            "leagueid": gs[0].get("leagueid"), "tier": gs[0].get("tier")}


# ── writers used by the backfill ─────────────────────────────────────────────
def save_games(games: list) -> int:
    """Store game rows (from client.games_between / pro_matches). A game
    already stored keeps its players_loaded and attempts."""
    if not games or _Session is None:
        return 0
    when = _now()
    keep = _cols(TABLES["games"])
    rows = []
    for g in games:
        if not g.get("id"):
            continue
        rows.append({**{k: v for k, v in g.items() if k in keep and k not in ("players_loaded", "attempts")},
                     "fetched_at": when})
    return upsert("games", rows)


def save_leagues(games: list) -> int:
    """League rows (name, tier) from game rows; counts and the junk flag are
    refreshed from everything stored (refresh_leagues)."""
    seen = {}
    for g in games or []:
        lid = g.get("leagueid")
        if lid and lid not in seen:
            seen[lid] = {"id": lid, "name": g.get("league_name"), "tier": g.get("tier"), "updated_at": _now()}
    return upsert("leagues", list(seen.values()))


def refresh_leagues() -> int:
    """Recount each league's games and series in the store; set junk."""
    if _Session is None:
        return 0
    try:
        with _Session() as s:
            res = s.execute(text("select leagueid, count(*), count(distinct series_id) from dota2_games "
                                 "group by leagueid")).all()
        names = {r["id"]: r for r in rows("leagues")}
        out = []
        for lid, n, ns in res:
            if lid is None:
                continue
            nm = (names.get(lid) or {}).get("name")
            out.append({"id": lid, "games": int(n), "series": int(ns or 0),
                        "junk": 1 if is_junk_league(nm, int(n), int(ns or 0)) else 0})
        return upsert("leagues", out)
    except Exception as exc:  # noqa: BLE001
        log.warning("dota2 refresh_leagues failed: %s", str(exc)[:160])
        return 0


def save_players(game_rows: list, players: list) -> dict:
    """Store every player row of these games (players grouped by match_id)
    and mark each game whose ten rows arrived. Returns counts."""
    by_game = defaultdict(list)
    for p in players or []:
        by_game[p.get("match_id")].append(p)
    pg, done, tried = [], [], []
    for g in game_rows:
        ps = by_game.get(g["id"]) or []
        tried.append(g["id"])
        if len(ps) >= 10:
            pg.extend(player_game_rows(g, ps))
            done.append(g["id"])
    n = upsert("player_games", pg)
    prev = {r["id"]: r for r in rows("games", {"id": tried})} if tried else {}
    marks = []
    for gid in tried:
        att = int((prev.get(gid) or {}).get("attempts") or 0) + 1
        marks.append({"id": gid, "players_loaded": 1 if gid in done else 0, "attempts": att})
    upsert("games", marks)
    return {"player_rows": n, "games_loaded": len(done), "games_missing": len(tried) - len(done)}


def rebuild_series(series_ids) -> int:
    """Recompute game numbers and completeness for these series from the
    stored games; writes dota2_series and the game_number columns."""
    ids = sorted({int(s) for s in series_ids if s})
    if not ids or _Session is None:
        return 0
    n = 0
    when = _now()
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        games = rows("games", {"series_id": chunk})
        by = defaultdict(list)
        for g in games:
            by[g["series_id"]].append(g)
        srows, grows = [], []
        for sid, gs in by.items():
            st = series_state(gs)
            if not st:
                continue
            nums = st.pop("numbers")
            srows.append({"id": sid, **st, "updated_at": when})
            grows.extend({"id": gid, "game_number": num} for gid, num in nums.items())
        upsert("series", srows)
        upsert("games", grows)
        try:
            with _Session() as s:
                for gr in grows:
                    s.execute(text("update dota2_player_games set game_number = :n where match_id = :m"),
                              {"n": gr["game_number"], "m": gr["id"]})
                s.commit()
        except Exception as exc:  # noqa: BLE001
            log.warning("dota2 game numbers failed: %s", str(exc)[:160])
        n += len(srows)
    return n


# ── readers ──────────────────────────────────────────────────────────────────
def _as_dict(obj) -> dict:
    return {c.key: getattr(obj, c.key) for c in inspect(obj).mapper.column_attrs}


def rows(table: str, where: dict = None, order_by: str = None, desc: bool = False,
         limit: int = None, since: str = None, date_col: str = None) -> list:
    """Generic read: equality / IN filters, optional ISO `since` on date_col."""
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
        log.warning("dota2 store read %s failed: %s", table, str(exc)[:160])
        return []


def fetch(table: str, columns=None, since: str = None, date_col: str = None) -> list:
    """A fast bulk read (Core select, plain dicts; no ORM objects) of some
    columns of one table — what the service's context reads."""
    if _Session is None:
        return []
    cls = TABLES[table]
    try:
        cols = [getattr(cls, c) for c in (columns or sorted(_cols(cls)))]
        q = select(*cols)
        if since and date_col:
            q = q.where(getattr(cls, date_col) >= since)
        with _Session() as s:
            return [dict(r) for r in s.execute(q).mappings().all()]
    except Exception as exc:  # noqa: BLE001
        log.warning("dota2 store fetch %s failed: %s", table, str(exc)[:160])
        return []


def player_games(account_id: int = None, since: str = None, limit: int = None) -> list:
    """Per-game player rows, newest first."""
    where = {"account_id": int(account_id)} if account_id is not None else {}
    return rows("player_games", where, order_by="date", desc=True, limit=limit, since=since, date_col="date")


def all_player_games(since: str = None) -> list:
    return rows("player_games", order_by="date", desc=True, since=since, date_col="date")


def games(since: str = None) -> list:
    return rows("games", order_by="start", since=since, date_col="start")


def series(since: str = None) -> list:
    return rows("series", order_by="start", since=since, date_col="start")


def teams() -> dict:
    return {t["id"]: t for t in rows("teams")}


def players() -> list:
    return rows("players")


def leagues() -> dict:
    return {lg["id"]: lg for lg in rows("leagues")}


def stamp():
    """(games stored, the newest game's ISO start) — what readiness reads."""
    if _Session is None:
        return 0, None
    try:
        with _Session() as s:
            n = s.execute(select(func.count()).select_from(TABLES["games"])).scalar() or 0
            newest = s.execute(select(func.max(TABLES["games"].start))).scalar()
        return int(n), newest
    except Exception as exc:  # noqa: BLE001
        log.warning("dota2 store stamp failed: %s", str(exc)[:160])
        return 0, None


def counts() -> dict:
    if _Session is None:
        return {}
    out = {}
    try:
        with _Session() as s:
            for name, cls in TABLES.items():
                out[name] = s.execute(select(func.count()).select_from(cls)).scalar() or 0
    except Exception as exc:  # noqa: BLE001
        log.warning("dota2 store counts failed: %s", str(exc)[:160])
    return out


# ── shadow log ───────────────────────────────────────────────────────────────
def log_shadow(proj_rows: list) -> int:
    """Insert shadow projections; a row already logged (same slate, book,
    player, market, line, model version) is left as it was. Returns rows
    inserted."""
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
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.warning("dota2 shadow log failed: %s", str(exc)[:200])
        return 0


def shadow_rows(slate_date: str = None, result: str = None) -> list:
    where = {}
    if slate_date:
        where["slate_date"] = slate_date
    if result:
        where["result"] = result
    return rows("shadow", where, order_by="id")


def grade_shadow(shadow_id: int, actual: float, void: bool = False, series_id: int = None) -> bool:
    """Grade one shadow row from the lean's side. W/L/PUSH, or VOID (a map 3
    that was not played); no posting. `series_id` (optional) records the
    series the grade was read from."""
    if _Session is None:
        return False
    try:
        with _Session() as s:
            o = s.get(TABLES["shadow"], int(shadow_id))
            if o is None or o.line is None:
                return False
            if series_id is not None:
                o.series_id = int(series_id)
            if void:
                o.result, o.graded_at = "VOID", _now()
                s.commit()
                return True
            if actual is None:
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
        log.warning("dota2 shadow grade failed: %s", str(exc)[:160])
        return False
