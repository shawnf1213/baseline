"""
League of Legends corpus + shadow log — SQLAlchemy tables on their OWN
metadata (a copy of esports/dota2/store.py; docs/models/INTERFACE.md).

SEPARATE TABLES, SAME DATABASE. Every table here is lol_*; nothing is a
`sport` column on a shared table, so no other sport's query can pool a LoL row
(NORTH_STAR rule 3). The shadow log also carries sport="lol" on every row.

OWN METADATA, NOT database.Base:
    init("sqlite:///path.sqlite")   a local file (backfill, backtest)
    init("sqlite://")               in-memory (tests)
    init()                          ESPORTS_DB_URL if set, else the backend's
                                    own engine once database.init_db() ran
create_all is CREATE TABLE IF NOT EXISTS — it never drops or alters data.

NAMING (Leaguepedia's keys are strings):
    lol_tournaments     one tournament page (OverviewPage): league, region,
                        level, our tier (1 = Primary, 2 = tier-2 league)
    lol_series          one series, Leaguepedia MatchId: best-of, score,
                        completeness (rebuild_series)
    lol_games           one game, Leaguepedia GameId: game number, start,
                        length in minutes, teams, winner, team kills
    lol_player_games    one player in one game, (game_id, player = his page)
    lol_players         one player page: newest handle, team, role
    lol_teams           a team name as the scoreboards print it, with its
                        short code ("GEN") when Leaguepedia has one
    lol_windows         backfill windows already read (resumable)
    lol_shadow          autoincrement, unique on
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
from collections import Counter, defaultdict

log = logging.getLogger("baseline.esports.lol.store")

SPORT = "lol"

_engine = None
_Session = None
_own_engine = False

try:
    from sqlalchemy import (Column, Float, Integer, String, Text, UniqueConstraint,
                            create_engine, func, inspect, select, text)
    from sqlalchemy.orm import declarative_base, sessionmaker
    from sqlalchemy.pool import StaticPool
    Base = declarative_base()
    _SA_OK = True
except Exception:  # noqa: BLE001
    _SA_OK = False
    Base = object  # type: ignore


if _SA_OK:
    class LolTournament(Base):
        __tablename__ = "lol_tournaments"
        overview_page = Column(String, primary_key=True)
        name = Column(String)
        league = Column(String, index=True)
        region = Column(String)
        year = Column(String)
        level = Column(String)                       # Primary / Secondary
        tier = Column(Integer)                       # 1 Primary, 2 tier-2 league
        international = Column(Integer, default=0)
        is_official = Column(Integer)
        is_qualifier = Column(Integer)
        is_playoffs = Column(Integer)
        date_start = Column(String)
        date_end = Column(String)
        event_type = Column(String)
        updated_at = Column(String)

    class LolTeam(Base):
        __tablename__ = "lol_teams"
        name = Column(String, primary_key=True)      # as the scoreboards print it
        short = Column(String, index=True)           # "GEN", "BLG"
        region = Column(String)
        overview_page = Column(String)
        updated_at = Column(String)

    class LolSeries(Base):
        __tablename__ = "lol_series"
        id = Column(String, primary_key=True)        # Leaguepedia MatchId
        overview_page = Column(String, index=True)
        league = Column(String)
        tier = Column(Integer)
        international = Column(Integer, default=0)
        best_of = Column(Integer)                    # MatchSchedule BestOf (inferred when missing)
        team1 = Column(String, index=True)
        team2 = Column(String, index=True)
        team1_score = Column(Integer)
        team2_score = Column(Integer)
        winner = Column(Integer)                     # 1 / 2 (MatchSchedule)
        ff = Column(String)                          # forfeit marker
        sched_start = Column(String)                 # scheduled start, ISO UTC
        start = Column(String, index=True)           # first stored game's start, ISO UTC
        games = Column(Integer)                      # games stored
        complete = Column(Integer, default=0)        # 1 = the stored games make a finished series
        updated_at = Column(String)

    class LolGame(Base):
        __tablename__ = "lol_games"
        id = Column(String, primary_key=True)        # Leaguepedia GameId
        series_id = Column(String, index=True)
        overview_page = Column(String)
        league = Column(String)
        tier = Column(Integer)
        international = Column(Integer, default=0)
        game_number = Column(Integer)                # N_GameInMatch
        start = Column(String, index=True)           # ISO UTC
        start_time = Column(Integer, index=True)     # epoch seconds
        duration_min = Column(Float)
        team1 = Column(String, index=True)
        team2 = Column(String, index=True)
        winner_team = Column(String)
        team1_kills = Column(Integer)
        team2_kills = Column(Integer)
        team1_gold = Column(Integer)
        team2_gold = Column(Integer)
        patch = Column(String)
        updated_at = Column(String)

    class LolPlayerGame(Base):
        __tablename__ = "lol_player_games"
        game_id = Column(String, primary_key=True)
        player = Column(String, primary_key=True)    # Leaguepedia page (Link)
        name = Column(String, index=True)            # his handle that game
        series_id = Column(String, index=True)
        game_number = Column(Integer)
        start_time = Column(Integer, index=True)
        date = Column(String, index=True)            # game start, ISO UTC
        overview_page = Column(String)
        league = Column(String)
        tier = Column(Integer)
        international = Column(Integer, default=0)
        team = Column(String, index=True)
        opponent = Column(String, index=True)
        won = Column(Integer)
        side = Column(Integer)
        role = Column(String)                        # top / jungle / mid / bot / support
        pos = Column(Integer)                        # 1..5 in that order
        champion = Column(String)
        kills = Column(Integer)
        deaths = Column(Integer)
        assists = Column(Integer)
        gold = Column(Integer)
        cs = Column(Integer)
        damage = Column(Integer)
        vision = Column(Float)
        team_kills = Column(Integer)
        opp_kills = Column(Integer)
        duration_min = Column(Float)

    class LolPlayer(Base):
        __tablename__ = "lol_players"
        id = Column(String, primary_key=True)        # Leaguepedia page (Link)
        name = Column(String, index=True)            # newest handle
        team = Column(String)
        role = Column(String)
        games = Column(Integer)
        last_date = Column(String)
        updated_at = Column(String)

    class LolWindow(Base):
        __tablename__ = "lol_windows"
        start = Column(String, primary_key=True)     # ISO UTC
        end = Column(String)
        games = Column(Integer)
        players = Column(Integer)
        series = Column(Integer)
        done = Column(Integer, default=0)
        fetched_at = Column(String)

    class LolShadow(Base):
        """Projections logged in SHADOW. Never posted (NORTH_STAR rule 4)."""
        __tablename__ = "lol_shadow"
        __table_args__ = (UniqueConstraint("slate_date", "book", "player_key", "market", "line",
                                           "model_version", name="uq_lol_shadow"),)
        id = Column(Integer, primary_key=True, autoincrement=True)
        sport = Column(String, default=SPORT, nullable=False)
        created_at = Column(String)
        slate_date = Column(String, index=True)
        book = Column(String)
        player = Column(String)
        player_key = Column(String, index=True)
        player_id = Column(String)
        team = Column(String)
        opponent = Column(String)
        series_id = Column(String)
        start = Column(String)
        market = Column(String)                      # kills_m12 / assists_m12 / deaths_m12 / kills_m3 / kills_m1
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

    TABLES = {"tournaments": LolTournament, "teams": LolTeam, "series": LolSeries, "games": LolGame,
              "player_games": LolPlayerGame, "players": LolPlayer, "windows": LolWindow, "shadow": LolShadow}
else:  # pragma: no cover
    TABLES = {}


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def _epoch(iso: str):
    try:
        return int(_dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp())
    except (TypeError, ValueError):
        return None


# ── engine ───────────────────────────────────────────────────────────────────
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
        log.exception("lol store init failed: %s", exc)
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
        log.warning("lol store upsert %s failed: %s", table, str(exc)[:200])
        return 0


# ── derived columns (pure) ───────────────────────────────────────────────────
def player_game_rows(game: dict, players: list) -> list:
    """The stored rows for one game's players, with what comes from the game
    itself: its number, start, length, tier, and each side's kills."""
    out = []
    kills = {game.get("team1"): game.get("team1_kills"), game.get("team2"): game.get("team2_kills")}
    for p in players:
        if not p.get("player"):
            continue
        team, opp = p.get("team"), p.get("opponent")
        won = p.get("won")
        if won is None and game.get("winner_team") and team:
            won = 1 if team == game["winner_team"] else 0
        out.append({
            "game_id": game.get("id"), "player": p["player"], "name": p.get("name"),
            "series_id": game.get("series_id") or p.get("series_id"), "game_number": game.get("game_number"),
            "start_time": _epoch(game.get("start") or p.get("date")), "date": game.get("start") or p.get("date"),
            "overview_page": game.get("overview_page") or p.get("overview_page"), "league": game.get("league"),
            "tier": game.get("tier"), "international": game.get("international") or 0,
            "team": team, "opponent": opp, "won": won, "side": p.get("side"), "role": p.get("role"),
            "pos": p.get("pos"),
            **{k: p.get(k) for k in ("champion", "kills", "deaths", "assists", "gold", "cs", "damage", "vision")},
            "team_kills": p.get("team_kills") if p.get("team_kills") is not None else kills.get(team),
            "opp_kills": kills.get(opp), "duration_min": game.get("duration_min"),
        })
    return out


def infer_best_of(wins_max: int, n_games: int):
    if not n_games:
        return None
    if wins_max >= 3:
        return 5
    if wins_max == 2:
        return 3
    return 1 if n_games == 1 else None


def series_state(games: list, sched: dict = None) -> dict:
    """Game numbers, score and completeness for one series' stored games.
    `sched` is its MatchSchedule row (best-of, forfeit), when stored."""
    gs = sorted([g for g in games if g.get("start")], key=lambda g: (g.get("game_number") or 0, g["start"]))
    if not gs:
        return {}
    sched = sched or {}
    teams = [t for t in (gs[0].get("team1"), gs[0].get("team2"))]
    wins = Counter()
    same = True
    for g in gs:
        if {g.get("team1"), g.get("team2")} != set(teams):
            same = False
            continue
        if g.get("winner_team"):
            wins[g["winner_team"]] += 1
    w1, w2 = wins.get(teams[0], 0), wins.get(teams[1], 0)
    n = len(gs)
    nums = [g.get("game_number") for g in gs]
    contiguous = nums == list(range(1, n + 1))
    bo = sched.get("best_of") or infer_best_of(max(w1, w2), n)
    need = {1: 1, 3: 2, 5: 3}.get(bo)
    if bo == 2:
        complete = n == 2 and w1 + w2 == 2
    elif need is None:
        complete = False
    else:
        complete = max(w1, w2) == need and w1 + w2 == n
        if complete and bo == 3 and n == 3:                 # a 2-1: games 1-2 must split 1-1
            complete = gs[0].get("winner_team") != gs[1].get("winner_team")
    ff = (sched.get("ff") or "").strip()
    complete = bool(complete and same and contiguous and None not in teams and not ff)
    return {"team1": teams[0], "team2": teams[1], "start": gs[0]["start"], "games": n,
            "team1_score": w1, "team2_score": w2, "best_of": bo, "complete": 1 if complete else 0,
            "overview_page": gs[0].get("overview_page"), "league": gs[0].get("league"), "tier": gs[0].get("tier"),
            "international": gs[0].get("international") or 0}


# ── writers used by the backfill ─────────────────────────────────────────────
def save_tournaments(rows: list) -> int:
    when = _now()
    return upsert("tournaments", [{**t, "updated_at": when} for t in rows or [] if t.get("overview_page")])


def save_games(games: list) -> int:
    when = _now()
    rows = []
    for g in games or []:
        if not g.get("id") or g.get("tier") is None:
            continue
        rows.append({**g, "start_time": _epoch(g.get("start")), "updated_at": when})
    return upsert("games", rows)


def save_series_rows(series: list) -> int:
    """MatchSchedule rows (best-of, the official score, forfeits); the
    stored-games columns come from rebuild_series."""
    when = _now()
    keep = ("id", "overview_page", "league", "tier", "international", "best_of", "team1", "team2",
            "winner", "ff", "sched_start")
    rows = [{**{k: s.get(k) for k in keep}, "updated_at": when} for s in series or []
            if s.get("id") and s.get("tier") is not None]
    return upsert("series", rows)


def save_players(games: list, players: list) -> int:
    """Store every player row of these games (players matched to their game
    by GameId; a row whose game is not in `games` is skipped)."""
    by_game = defaultdict(list)
    for p in players or []:
        by_game[p.get("game_id")].append(p)
    gmap = {g.get("id"): g for g in games or [] if g.get("id")}
    missing = [gid for gid in by_game if gid and gid not in gmap]
    if missing:                       # a row whose game fell in a neighbouring window: read it back
        for i in range(0, len(missing), 400):
            for g in rows("games", {"id": missing[i:i + 400]}):
                gmap[g["id"]] = g
    out = []
    for gid, ps in by_game.items():
        g = gmap.get(gid)
        if g and g.get("tier") is not None:
            out.extend(player_game_rows(g, ps))
    return upsert("player_games", out)


def rebuild_series(series_ids) -> int:
    """Recompute score, start and completeness of these series from the
    stored games (and their MatchSchedule row)."""
    ids = sorted({s for s in series_ids if s})
    if not ids or _Session is None:
        return 0
    n = 0
    when = _now()
    for i in range(0, len(ids), 400):
        chunk = ids[i:i + 400]
        games = rows("games", {"series_id": chunk})
        sched = {s["id"]: s for s in rows("series", {"id": chunk})}
        by = defaultdict(list)
        for g in games:
            by[g["series_id"]].append(g)
        out = []
        for sid, gs in by.items():
            st = series_state(gs, sched.get(sid))
            if st:
                out.append({"id": sid, **st, "updated_at": when})
        n += upsert("series", out)
    return n


def refresh_players() -> int:
    """lol_players from the stored rows: each page's newest handle, team and
    role, and his game count (no extra API call)."""
    if _Session is None:
        return 0
    try:
        with _Session() as s:
            res = s.execute(text("select player, name, team, role, date from lol_player_games "
                                 "order by date")).all()
        acc = {}
        for player, name, team, role, date in res:
            a = acc.setdefault(player, {"id": player, "games": 0, "roles": Counter()})
            a["games"] += 1
            a.update(name=name or a.get("name"), team=team or a.get("team"), last_date=date)
            if role:
                a["roles"][role] += 1
        when = _now()
        out = []
        for a in acc.values():
            roles = a.pop("roles")
            out.append({**a, "role": roles.most_common(1)[0][0] if roles else None, "updated_at": when})
        return upsert("players", out)
    except Exception as exc:  # noqa: BLE001
        log.warning("lol refresh_players failed: %s", str(exc)[:160])
        return 0


def mark_window(start: str, end: str, counts: dict, done: bool) -> int:
    return upsert("windows", [{"start": start, "end": end, "games": counts.get("games"),
                               "players": counts.get("players"), "series": counts.get("series"),
                               "done": 1 if done else 0, "fetched_at": _now()}])


def window_done(start: str) -> bool:
    if _Session is None:
        return False
    try:
        with _Session() as s:
            o = s.get(TABLES["windows"], start)
            return bool(o and o.done)
    except Exception:  # noqa: BLE001
        return False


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
        log.warning("lol store read %s failed: %s", table, str(exc)[:160])
        return []


def fetch(table: str, columns=None, since: str = None, date_col: str = None) -> list:
    """A fast bulk read (Core select, plain dicts) of some columns of one
    table — what the service's context reads."""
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
        log.warning("lol store fetch %s failed: %s", table, str(exc)[:160])
        return []


def player_games(player: str = None, since: str = None, limit: int = None) -> list:
    where = {"player": player} if player else {}
    return rows("player_games", where, order_by="date", desc=True, limit=limit, since=since, date_col="date")


def games(since: str = None) -> list:
    return rows("games", order_by="start", since=since, date_col="start")


def series(since: str = None) -> list:
    return rows("series", order_by="start", since=since, date_col="start")


def teams() -> dict:
    return {t["name"]: t for t in rows("teams")}


def players() -> list:
    return rows("players")


def tournaments() -> dict:
    return {t["overview_page"]: t for t in rows("tournaments")}


def stamp(tier: int = None):
    """(games stored, the newest game's ISO start) — what readiness reads;
    with `tier`, games of that tier only."""
    if _Session is None:
        return 0, None
    try:
        cls = TABLES["games"]
        with _Session() as s:
            qn = select(func.count()).select_from(cls)
            qm = select(func.max(cls.start))
            if tier is not None:
                qn, qm = qn.where(cls.tier == int(tier)), qm.where(cls.tier == int(tier))
            n = s.execute(qn).scalar() or 0
            newest = s.execute(qm).scalar()
        return int(n), newest
    except Exception as exc:  # noqa: BLE001
        log.warning("lol store stamp failed: %s", str(exc)[:160])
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
        log.warning("lol store counts failed: %s", str(exc)[:160])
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
        log.warning("lol shadow log failed: %s", str(exc)[:200])
        return 0


def shadow_rows(slate_date: str = None, result: str = None) -> list:
    where = {}
    if slate_date:
        where["slate_date"] = slate_date
    if result:
        where["result"] = result
    return rows("shadow", where, order_by="id")


def grade_shadow(shadow_id: int, actual: float, void: bool = False) -> bool:
    """Grade one shadow row from the lean's side. W/L/PUSH, or VOID (a map 3
    that was not played); no posting."""
    if _Session is None:
        return False
    try:
        with _Session() as s:
            o = s.get(TABLES["shadow"], int(shadow_id))
            if o is None or o.line is None:
                return False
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
        log.warning("lol shadow grade failed: %s", str(exc)[:160])
        return False
