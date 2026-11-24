"""League of Legends player-prop model (docs/models/INTERFACE.md) — offline tests.

Pins:
  * the Leaguepedia Cargo parsers on saved, trimmed real payloads
    (tests/fixtures/lol: one LCK best-of-three that went 2-1 — T1 vs
    OKSavingsBank BRION, 2024-07-10 — its 30 player rows, its schedule row,
    two tournament rows, a `ratelimited` answer), the scope condition, and a
    client that never raises, backs off on `ratelimited`, caches and keeps a
    daily budget;
  * the store against in-memory SQLite: games, series and players written,
    re-written without duplicates, series completeness and best-of, players
    refreshed from the rows, resumable windows, the shadow log unique and
    graded (VOID for an unplayed map 3);
  * the stats: positions from roles, the count curve recovering known length
    / environment elasticities, shrinkage and the won/lost split, the
    walk-forward Elo strictly before a time with league offsets moved only by
    inter-league games, the kill environment strictly before a time, the
    series-strength nodes keeping the marginal, the duration and dispersion
    fits recovering known values, series values;
  * the model: the NB is core.odds', pmfs sum to one, maps 1-2 mean = twice a
    game's, the frailty and the series strength widen the sum without moving
    its mean, map 3 is priced as a decider in a BO3 and as played in a BO5, a
    BO1 has no maps 1-2, the lean agrees with the fair line, model.py's
    interface hands over to service.py;
  * the interface: project / price_board / search / player_log on a context
    built from a synthetic league, {} where it cannot price, the format from
    the stored schedule, display_drivers, ready();
  * the backtest: proxy lines, the calibration walk, the criteria, and a walk
    on the synthetic league with no look-ahead.

    cd backend && py -3 -m unittest tests.test_esports_lol -v

No network and no Postgres.
"""
import datetime as _dt
import json
import math
import os
import random
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from esports.lol import backfill, backtest, client, lines, model, service, stats, store  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "lol")


def fx(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as fh:
        return json.load(fh)


def fixture_games():
    return [client.parse_game(r) for r in fx("cargo_games.json")]


def fixture_players():
    return [client.parse_player(r) for r in fx("cargo_players.json")]


def fixture_series():
    return [client.parse_series(r) for r in fx("cargo_schedule.json")]


# ═════════════════════════════════════════════════════════════════════════════
class ClientParsers(unittest.TestCase):
    def test_parse_game(self):
        g = fixture_games()[0]
        self.assertEqual(g["id"], "LCK/2024 Season/Summer Season_Week 4_1_1")
        self.assertEqual(g["series_id"], "LCK/2024 Season/Summer Season_Week 4_1")
        self.assertEqual((g["team1"], g["team2"], g["winner_team"]), ("T1", "OKSavingsBank BRION", "T1"))
        self.assertEqual((g["team1_kills"], g["team2_kills"], g["game_number"]), (17, 8, 1))
        self.assertAlmostEqual(g["duration_min"], 23.75)
        self.assertEqual(g["start"], "2024-07-10T08:07:00Z")
        self.assertEqual((g["league"], g["tier"], g["international"]), ("LoL Champions Korea", 1, 0))

    def test_parse_player_and_roles(self):
        ps = fixture_players()
        self.assertEqual(len(ps), 30)
        z = next(p for p in ps if p["player"] == "Zeus" and p["game_id"].endswith("_1"))
        self.assertEqual((z["role"], z["pos"], z["won"], z["kills"], z["deaths"], z["assists"]),
                         ("top", 1, 1, 1, 3, 3))
        self.assertEqual(z["date"], "2024-07-10T08:07:00Z")
        self.assertEqual(sorted({p["pos"] for p in ps}), [1, 2, 3, 4, 5])
        for p in ps:
            for k in ("kills", "deaths", "assists"):
                self.assertIsInstance(p[k], int)
        self.assertIsNone(client.parse_player({"link": "X", "role": "Coach", "win": "?"})["pos"])
        self.assertEqual(client.parse_player({"name": "Handle", "gameid": "g"})["player"], "Handle")

    def test_parse_series_tournament_and_tiers(self):
        s = fixture_series()[0]
        self.assertEqual((s["best_of"], s["team1_score"], s["team2_score"], s["tier"]), (3, 2, 1, 1))
        self.assertEqual(s["sched_start"], "2024-07-10T08:00:00Z")
        ts = [client.parse_tournament(r) for r in fx("cargo_tournaments.json")]
        self.assertEqual(ts[0]["tier"], None)                       # a cup outside the scope
        self.assertEqual((ts[1]["tier"], ts[1]["international"]), (1, 1))
        self.assertEqual(client.tier_of("Secondary", "LCK Challengers League"), 2)
        self.assertEqual(client.tier_of("Showmatch", "LoL Classic Showmatch"), None)
        self.assertEqual(client.iso("2026-11-21 19:56:00"), "2026-11-21T19:56:00Z")
        self.assertIsNone(client.iso(""))
        self.assertEqual(client.cargo_dt("2026-11-21T19:56:00Z"), "2026-11-21 19:56:00")

    def test_scope_conditions(self):
        a = client.scope_where("T", "all")
        self.assertIn("T.TournamentLevel = 'Primary' OR T.League IN (", a)
        self.assertIn("'LCK Challengers League'", a)
        self.assertEqual(client.scope_where("T", "primary"), "T.TournamentLevel = 'Primary'")
        self.assertIn("T.TournamentLevel = 'Secondary' AND", client.scope_where("T", "secondary"))

    def test_cargo_never_raises_backs_off_and_budget(self):
        from src.books import http as H
        slept = []
        with mock.patch.object(client, "_sleep", lambda s: slept.append(s)):
            def boom(*a, **k):
                raise H.Unavailable("x")
            with mock.patch.object(H, "get_json", boom):
                self.assertIsNone(client.cargo("T", "T.Name=name"))
            with mock.patch.object(H, "get_json", lambda *a, **k: (_ for _ in ()).throw(H.Blocked("cf"))):
                self.assertIsNone(client.cargo("T", "T.Name=name"))
            with mock.patch.object(H, "get_json", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("bug"))):
                self.assertIsNone(client.cargo("T", "T.Name=name"))
            answers = [fx("cargo_ratelimited.json"), fx("cargo_ratelimited.json"),
                       {"cargoquery": [{"title": {"name": "A"}}, {"title": {"name": "B"}}]}]
            with mock.patch.object(H, "get_json", lambda *a, **k: answers.pop(0)):
                self.assertEqual(client.cargo("T", "T.Name=name"), [{"name": "A"}, {"name": "B"}])
            self.assertEqual(slept[-2:], [client.BACKOFF_S[0], client.BACKOFF_S[1]])
            with mock.patch.object(H, "get_json", lambda *a, **k: fx("cargo_ratelimited.json")):
                self.assertIsNone(client.cargo("T", "T.Name=name"))         # gives up after the last backoff
            with mock.patch.object(H, "get_json", lambda *a, **k: {"error": {"code": "internal_api_error"}}):
                self.assertIsNone(client.cargo("T", "T.Name=name"))
            with mock.patch.object(H, "get_json", lambda *a, **k: {"cargoquery": []}):
                with mock.patch.object(client, "DAILY_CAP", 0):
                    with mock.patch.dict(client._budget, {"day": None, "used": 0}):
                        self.assertIsNone(client.cargo("T", "T.Name=name"))

    def test_cargo_limit_paging_and_cache(self):
        from src.books import http as H
        seen = []

        def fake(url, headers=None, params=None, **k):
            seen.append(dict(params))
            off = int(params["offset"])
            n = client.CARGO_LIMIT if off == 0 else 3
            return {"cargoquery": [{"title": {"i": str(off + i)}} for i in range(n)]}
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(client.CACHE, {"dir": d}), mock.patch.object(H, "get_json", fake):
                rows = client.cargo_all("SG", "SG.GameId=gameid", where="x", cache=True, max_pages=5)
                self.assertEqual(len(rows), client.CARGO_LIMIT + 3)
                self.assertEqual([p["offset"] for p in seen], ["0", str(client.CARGO_LIMIT)])
                self.assertEqual(seen[0]["limit"], str(client.CARGO_LIMIT))
                again = client.cargo_all("SG", "SG.GameId=gameid", where="x", cache=True, max_pages=5)
                self.assertEqual(again, rows)
                self.assertEqual(len(seen), 2)                                # served from the cache
                client.cargo("T", "f", limit=5000)
                self.assertEqual(seen[-1]["limit"], str(client.CARGO_LIMIT))  # never above the anonymous cap


# ═════════════════════════════════════════════════════════════════════════════
class Store(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(store.init("sqlite://"))
        for cls in store.TABLES.values():
            with store._Session() as s:
                s.query(cls).delete()
                s.commit()
        self.games = fixture_games()
        store.save_games(self.games)
        store.save_series_rows(fixture_series())
        self.n_players = store.save_players(self.games, fixture_players())
        store.rebuild_series({g["series_id"] for g in self.games})
        store.refresh_players()

    def test_counts_and_idempotent(self):
        self.assertEqual(self.n_players, 30)
        c = store.counts()
        # 12 players: BRION swapped its mid and bot laners for one game
        self.assertEqual((c["games"], c["player_games"], c["series"], c["players"]), (3, 30, 1, 12))
        store.save_games(self.games)
        store.save_players(self.games, fixture_players())
        c = store.counts()
        self.assertEqual((c["games"], c["player_games"]), (3, 30))

    def test_player_rows_derived(self):
        rows = store.player_games()
        g1 = [r for r in rows if r["game_number"] == 1]
        self.assertEqual(len(g1), 10)
        t1 = [r for r in g1 if r["team"] == "T1"]
        self.assertTrue(all(r["won"] == 1 and r["team_kills"] == 17 and r["opp_kills"] == 8 for r in t1))
        self.assertTrue(all(abs(r["duration_min"] - 23.75) < 1e-9 for r in g1))
        self.assertEqual(sorted(r["pos"] for r in t1), [1, 2, 3, 4, 5])
        self.assertEqual({r["tier"] for r in rows}, {1})
        faker = store.player_games("Faker")
        self.assertEqual(len(faker), 3)
        self.assertEqual(faker[0]["game_number"], 3)                         # newest first

    def test_series_state(self):
        s = store.rows("series")[0]
        self.assertEqual((s["best_of"], s["games"], s["complete"]), (3, 3, 1))
        self.assertEqual(sorted((s["team1_score"], s["team2_score"])), [1, 2])
        self.assertEqual(s["start"], "2024-07-10T08:07:00Z")
        self.assertEqual(s["sched_start"], "2024-07-10T08:00:00Z")

    def test_series_state_rules(self):
        def g(n, w, a="A", b="B", t=None):
            return {"id": f"s_{n}", "series_id": "s", "game_number": n, "start": t or f"2026-01-01T1{n}:00:00Z",
                    "team1": a, "team2": b, "winner_team": w}
        self.assertEqual(store.series_state([g(1, "A"), g(2, "A")], {"best_of": 3})["complete"], 1)
        self.assertEqual(store.series_state([g(1, "A"), g(2, "A"), g(3, "B")], {"best_of": 3})["complete"], 0)
        self.assertEqual(store.series_state([g(1, "A"), g(3, "B")], {"best_of": 3})["complete"], 0)   # gap
        self.assertEqual(store.series_state([g(1, "A")], {"best_of": 1})["complete"], 1)
        self.assertEqual(store.series_state([g(1, "A"), g(2, "B")], {"best_of": 3})["complete"], 0)   # unfinished
        self.assertEqual(store.series_state([g(1, "A")], {"best_of": 1, "ff": "1"})["complete"], 0)    # forfeit
        five = [g(1, "A"), g(2, "B"), g(3, "A"), g(4, "A")]
        st = store.series_state(five, None)
        self.assertEqual((st["best_of"], st["complete"]), (5, 1))                     # inferred: 3 wins

    def test_windows_and_stamp(self):
        self.assertFalse(store.window_done("2026-01-01T00:00:00Z"))
        store.mark_window("2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z", {"games": 1}, done=True)
        self.assertTrue(store.window_done("2026-01-01T00:00:00Z"))
        n, newest = store.stamp()
        self.assertEqual((n, newest), (3, "2024-07-10T09:45:00Z"))
        self.assertEqual(len(store.fetch("player_games", ("player", "kills"))), 30)
        p = {x["id"]: x for x in store.players()}["Faker"]
        self.assertEqual((p["role"], p["games"], p["team"]), ("mid", 3, "T1"))

    def test_shadow_unique_graded_void(self):
        row = {"slate_date": "2027-01-20", "book": "underdog", "player": "Faker", "player_key": "faker",
               "market": "kills_m3", "line": 3.5, "lean": "OVER", "model_version": model.MODEL_VERSION,
               "inputs": {"x": 1}}
        self.assertEqual(store.log_shadow([row, dict(row)]), 1)
        sid = store.shadow_rows()[0]["id"]
        self.assertTrue(store.grade_shadow(sid, None, void=True))
        self.assertEqual(store.shadow_rows()[0]["result"], "VOID")
        self.assertTrue(store.grade_shadow(sid, 5))
        self.assertEqual(store.shadow_rows()[0]["result"], "W")

    def test_no_engine_degrades(self):
        with mock.patch.object(store, "_Session", None):
            self.assertEqual(store.rows("games"), [])
            self.assertEqual(store.upsert("games", [{"id": "x"}]), 0)
            self.assertEqual(store.stamp(), (0, None))
            self.assertEqual(store.fetch("games"), [])
            self.assertEqual(store.log_shadow([{"a": 1}]), 0)
            self.assertFalse(store.window_done("x"))

    def test_backfill_run_offline(self):
        calls = []

        def games_between(a, b, cache=False, scope="all"):
            calls.append((a, b, scope))
            return fixture_games() if a <= "2024-07-10T08:07:00Z" < b else []
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d, \
                mock.patch.object(client, "games_between", games_between), \
                mock.patch.object(client, "series_between", lambda a, b, cache=False, scope="all": fixture_series()
                                  if a <= "2024-07-10T08:00:00Z" < b else []), \
                mock.patch.object(client, "players_between", lambda a, b, cache=False, scope="all": fixture_players()
                                  if a <= "2024-07-10T08:07:00Z" < b else []), \
                mock.patch.object(client, "teams_named", lambda names, cache=False: [
                    {"name": "T1", "short": "T1"}, {"name": "OKSavingsBank BRION", "short": "BRO"}]):
            db = "sqlite:///" + os.path.join(d, "lol.sqlite").replace("\\", "/")
            now = _dt.datetime(2024, 9, 1, tzinfo=_dt.timezone.utc)
            rep = backfill.run(since="2024-06-15T00:00:00Z", db=db, now=now, scope="primary")
            self.assertEqual((rep["games"], rep["player_rows"], rep["failed_slices"]), (3, 30, 0))
            self.assertEqual(store.teams()["OKSavingsBank BRION"]["short"], "BRO")
            rep2 = backfill.run(since="2024-06-15T00:00:00Z", db=db, now=now, scope="primary")
            self.assertEqual(rep2["skipped_done"], 2)                        # frozen slices are not re-read
            self.assertEqual(rep2["slices"], 1)                              # the recent one is
            store.init("sqlite://")
        self.assertEqual({c[2] for c in calls}, {"primary"})


# ═════════════════════════════════════════════════════════════════════════════
class NameJoin(unittest.TestCase):
    PLAYERS = [{"id": "Faker", "name": "Faker", "team": "T1"},
               {"id": "Zeus (Choi Woo-je)", "name": "Zeus", "team": "Hanwha Life Esports"},
               {"id": "Zeus (Brazilian Player)", "name": "Zeus", "team": "LOUD"},
               {"id": "Ruler", "name": "Ruler", "team": "Gen.G"},
               {"id": "Bin", "name": "Bin", "team": "Bilibili Gaming"},
               {"id": "Elk", "name": "Elk", "team": "Bilibili Gaming"}]
    TEAMS = {"T1": {"short": "T1"}, "Hanwha Life Esports": {"short": "HLE"}, "LOUD": {"short": "LLL"},
             "Gen.G": {"short": "GEN"}, "Bilibili Gaming": {"short": "BLG"}, "Gen.G Global Academy": {"short": "GGA"}}

    def idx(self, games=None):
        return lines.build_index(self.PLAYERS, games)

    def test_handles_pages_and_ambiguity(self):
        ix = self.idx({"Faker": 300, "Zeus (Choi Woo-je)": 280, "Zeus (Brazilian Player)": 250, "Ruler": 200,
                       "Bin": 150, "Elk": 150})
        self.assertEqual(lines.resolve("Faker", None, ix, self.TEAMS)["id"], "Faker")
        self.assertEqual(lines.resolve("FAKER", None, ix, self.TEAMS)["id"], "Faker")
        self.assertIsNone(lines.resolve("Zeus", None, ix, self.TEAMS))                    # two real players
        self.assertEqual(lines.resolve("Zeus", "HLE", ix, self.TEAMS)["id"], "Zeus (Choi Woo-je)")
        self.assertEqual(lines.resolve("Zeus", "Hanwha Life", ix, self.TEAMS)["id"], "Zeus (Choi Woo-je)")
        self.assertIsNone(lines.resolve("Faker + Gumayusi", None, ix, self.TEAMS))       # combos never join
        self.assertIsNone(lines.resolve("", None, ix, self.TEAMS))
        ix2 = self.idx({"Zeus (Choi Woo-je)": 300, "Zeus (Brazilian Player)": 20})
        self.assertEqual(lines.resolve("Zeus", None, ix2, self.TEAMS)["id"], "Zeus (Choi Woo-je)")
        self.assertEqual(lines.page_handle("Zeus (Choi Woo-je)"), "Zeus")

    def test_teams(self):
        self.assertEqual(lines.team_for("GEN", self.TEAMS, active={"Gen.G"}), "Gen.G")
        self.assertEqual(lines.team_for("Gen.G Esports", self.TEAMS, active={"Gen.G"}), "Gen.G")
        self.assertEqual(lines.team_for("BLG", self.TEAMS), "Bilibili Gaming")
        self.assertEqual(lines.team_for("Hanwha Life Esports", self.TEAMS), "Hanwha Life Esports")
        self.assertIsNone(lines.team_for("Nobody", self.TEAMS))
        self.assertIsNone(lines.team_for(None, self.TEAMS))

    def test_fetch_lines_keeps_lol_and_isolates_failures(self):
        from src.books.schema import Offer
        good = mock.MagicMock(SPORTS=("lol",), fetch=lambda s: [
            Offer(book="underdog", sport="lol", market="kills_m12", player="Faker", line=7.5, over=-110),
            Offer(book="underdog", sport="lol", market="fantasy_m12", player="Faker", line=40.5, over=-110)])
        bad = mock.MagicMock(SPORTS=("lol",), fetch=mock.MagicMock(side_effect=RuntimeError("down")))

        def imp(name):
            if name.endswith("underdog"):
                return good
            if name.endswith("prizepicks"):
                return bad
            raise ImportError(name)
        with mock.patch("importlib.import_module", imp):
            offers, rep = lines.fetch_lines()
        self.assertEqual([o["market"] for o in offers], ["kills_m12"])
        self.assertIn("error", rep["prizepicks"])
        self.assertIn("error", rep["sleeper"])


# ═════════════════════════════════════════════════════════════════════════════
def _poisson(rnd, lam):
    if lam <= 0:
        return 0
    L, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rnd.random()
        if p <= L:
            return k
        k += 1


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeElo:
    def __init__(self, ratings):
        self.r = ratings

    def at(self, team, iso=None):
        return self.r.get(team, 1500.0)


class Stats(unittest.TestCase):
    def test_position_mode(self):
        rows = [{"pos": 3}] * 6 + [{"pos": 1}] * 4
        self.assertEqual(stats.position(rows)["pos"], 3)
        self.assertEqual(stats.position([{"pos": 4}, {"pos": 5}])["pos"], 4)      # tie: the newer
        self.assertIsNone(stats.position([])["pos"])

    def test_count_curve_recovers_elasticities(self):
        A, beta, kappa = 3.0, 0.6, 1.1
        b = {}
        for m in range(20, 50):
            for lv in (-0.2, -0.1, 0.0, 0.1, 0.2):
                b[(m, lv)] = [10.0 * A * (m / stats.M_REF) ** beta * math.exp(kappa * lv), 10.0]
        fit = stats.fit_count_curve(b)
        self.assertAlmostEqual(fit["A"], A, places=4)
        self.assertAlmostEqual(fit["beta"], beta, places=4)
        self.assertAlmostEqual(fit["kappa"], kappa, places=4)

    def test_rate_profile_level_and_split(self):
        refs = {"m_ref": stats.M_REF, 3: {"kills": {"W": {"A": 5.0, "beta": 0.5, "kappa": 1.0},
                                                    "L": {"A": 2.0, "beta": 1.2, "kappa": 1.0}}}}
        rows = [{"won": 1, "duration_min": stats.M_REF, "kills": 8, "pos": 3, "lv": 0.0} for _ in range(60)]
        prof = stats.rate_profile(rows, "kills", refs, pos=3, half_life=None, k_level=8, k_split=12)
        self.assertAlmostEqual(prof["level"], (60 * 8 + 8 * 5) / (60 * 5 + 8 * 5), places=6)
        self.assertAlmostEqual(prof["A_L"], 2.0 * prof["level"], places=6)          # no losses: his level
        self.assertAlmostEqual(stats.game_mean(prof, True, stats.M_REF * 4), prof["A_W"] * 2.0, places=9)
        self.assertAlmostEqual(stats.game_mean(prof, True, stats.M_REF, lv=0.1), prof["A_W"] * math.exp(0.1), places=9)
        # the same output in a bloodier environment is a lower level
        hot = [dict(r, lv=0.2) for r in rows]
        self.assertLess(stats.rate_profile(hot, "kills", refs, pos=3, half_life=None)["level"], prof["level"])

    def test_elo_book_and_league_offsets(self):
        g = []
        t = _dt.datetime(2026, 1, 1, tzinfo=_dt.timezone.utc)
        for i in range(40):                                   # two closed leagues
            g.append({"id": f"a{i}", "start": _iso(t + _dt.timedelta(hours=2 * i)), "team1": "A1", "team2": "A2",
                      "winner_team": "A1" if i % 3 else "A2", "league": "LA", "international": 0})
            g.append({"id": f"b{i}", "start": _iso(t + _dt.timedelta(hours=2 * i + 1)), "team1": "B1", "team2": "B2",
                      "winner_team": "B1" if i % 3 else "B2", "league": "LB", "international": 0})
        t2 = t + _dt.timedelta(days=10)
        for i in range(10):                                   # an international: league A wins
            g.append({"id": f"x{i}", "start": _iso(t2 + _dt.timedelta(hours=i)), "team1": "A2", "team2": "B1",
                      "winner_team": "A2", "league": "WORLDS", "international": 1})
        elo = stats.EloBook().feed(g)
        first = g[0]["start"]
        self.assertEqual(elo.at("A1", first), stats.ELO_BASE)                       # strictly before
        self.assertLess(elo.at("A1", g[2]["start"]), stats.ELO_BASE)                # A2 won the first game
        before = _iso(t2)
        self.assertGreater(elo.at("A1", before), stats.ELO_BASE)                    # A1 won 26 of 40
        self.assertAlmostEqual(elo._off_at("LA", before), 0.0)                     # domestic games never move offsets
        self.assertGreater(elo._off_at("LA", None), 0.0)
        self.assertLess(elo._off_at("LB", None), 0.0)
        # the offset reaches teams that never played abroad
        self.assertGreater(elo.at("A1") - elo.own("A1"), 0.0)
        self.assertEqual(elo.league_of("A1"), "LA")
        self.assertTrue(any(x[5] for x in elo.log) and not all(x[5] for x in elo.log))
        self.assertAlmostEqual(stats.p_game(1600, 1500, 1.0), 1 / (1 + 10 ** (-0.25)), places=9)
        self.assertAlmostEqual(stats.p_game(1500, 1500, 0.8), 0.5, places=12)

    def test_kill_env_strictly_before_and_shrunk(self):
        t = _dt.datetime(2026, 1, 1, tzinfo=_dt.timezone.utc)
        games = []
        for i in range(60):
            hot = i % 2 == 0
            games.append({"id": f"g{i}", "start": _iso(t + _dt.timedelta(hours=i)),
                          "team1": "H1" if hot else "C1", "team2": "H2" if hot else "C2",
                          "winner_team": "H1" if hot else "C1", "duration_min": 30.0,
                          "team1_kills": 20 if hot else 9, "team2_kills": 13 if hot else 6,
                          "league": "HOT" if hot else "COLD", "international": 0})
        kenv = stats.KillEnv().feed(games)
        self.assertGreater(kenv.tempo("H1"), kenv.tempo("C1"))
        self.assertAlmostEqual(kenv.tempo("H1"), 33 / 30.0, delta=0.01)
        self.assertGreater(kenv.env("H1", "H2"), 0.0)
        self.assertLess(kenv.env("C1", "C2"), 0.0)
        mixed = kenv.env("H1", "C1")
        self.assertTrue(kenv.env("C1", "C2") < mixed < kenv.env("H1", "H2"))
        g0 = games[0]
        self.assertAlmostEqual(kenv.by_game[g0["id"]], 0.0, places=9)               # nothing before: the reference
        later = kenv.by_game[games[-2]["id"]]
        self.assertAlmostEqual(later, kenv.env("H1", "H2", games[-2]["start"]), places=12)

    def test_series_strength_nodes(self):
        for p, s in ((0.5, 0.9), (0.7, 0.9), (0.62, 0.3)):
            nodes = stats.logitnormal_nodes(p, s)
            self.assertAlmostEqual(sum(w for _, w in nodes), 1.0, places=9)
            self.assertAlmostEqual(sum(q * w for q, w in nodes), p, places=7)
            self.assertGreater(stats.sweep_prob(p, s), p * p + (1 - p) ** 2)
        rnd = random.Random(3)
        indep, corr = [], []
        for _ in range(3000):
            p = rnd.uniform(0.35, 0.75)
            indep.append((p, (rnd.random() < p) == (rnd.random() < p)))
            z = 1 / (1 + math.exp(-(math.log(p / (1 - p)) + 1.2 * rnd.gauss(0, 1))))
            corr.append((p, (rnd.random() < z) == (rnd.random() < z)))
        self.assertLess(stats.fit_sweep_sigma(indep), 0.4)
        self.assertGreater(stats.fit_sweep_sigma(corr), 0.6)
        self.assertEqual(stats.fit_sweep_sigma(corr[:10]), 0.0)

    def test_duration_fit_recovers_terms(self):
        rnd = random.Random(7)
        ratings = {f"T{t}": 1500 + 40 * t for t in range(1, 11)}
        elo = FakeElo(ratings)
        a, b, c, e3 = 3.45, -0.2, -0.3, 0.06
        games = []
        t0 = _dt.datetime(2026, 5, 1, tzinfo=_dt.timezone.utc)

        class Env:
            by_game = {}
        for i in range(600):
            ta, tb = rnd.sample(sorted(ratings), 2)
            w = ta if rnd.random() < 0.5 else tb
            xw = (ratings[ta] - ratings[tb]) / 400 if w == ta else (ratings[tb] - ratings[ta]) / 400
            env = rnd.uniform(-0.3, 0.3)
            dec = i % 5 == 0
            mins = math.exp(a + b * xw + c * env + (e3 if dec else 0.0))
            gid = f"g{i}"
            Env.by_game[gid] = env
            games.append({"id": gid, "start": _iso(t0 + _dt.timedelta(hours=i)), "team1": ta, "team2": tb,
                          "winner_team": w, "duration_min": mins, "tier": 1, "best_of": 3,
                          "game_number": 3 if dec else 1})
        fit = stats.fit_duration(games, elo, "2026-01-01", "2027-01-01", kenv=Env, min_games=50)
        self.assertAlmostEqual(fit["a"], a, places=3)
        self.assertAlmostEqual(fit["b"], b, places=3)
        self.assertAlmostEqual(fit["c"], c, places=3)
        self.assertAlmostEqual(fit["e3"], e3, places=3)
        sc = stats.duration_scenarios(fit, 0.0)
        self.assertAlmostEqual(sum(w for _, w in sc), 1.0, places=9)
        self.assertGreater(stats.duration_scenarios(fit, 0.0, decider=True)[3][0], sc[3][0])
        self.assertLess(stats.duration_scenarios(fit, 0.5)[3][0], sc[3][0])                  # stomps are short
        self.assertEqual(stats.fit_duration(games[:10], elo, "2026-01-01", "2027-01-01")["n"], 0)

    def test_dispersion_fit_recovers_frailty(self):
        rnd = random.Random(11)
        s2, d = 0.05, 1.3
        shape = 1.0 / s2
        resid = []
        for i in range(12000):
            u = rnd.gammavariate(shape, 1.0 / shape)
            for _g in (1, 2):
                mu = rnd.uniform(2, 8)
                lam = mu * u
                resid.append(((i,), _poisson(rnd, rnd.gammavariate(lam / (d - 1.0), d - 1.0)), mu))
        fit = stats.fit_dispersion(resid)
        self.assertAlmostEqual(fit["s2"], s2, delta=0.012)
        self.assertAlmostEqual(fit["d"], d, delta=0.08)
        self.assertIsNone(stats.fit_dispersion(resid[:20])["s2"])

    def test_context_factors(self):
        self.assertEqual(stats.game_context(3, 3, False), "dec3")
        self.assertEqual(stats.game_context(3, 3, True), "inter")
        self.assertEqual(stats.game_context(5, 1, False), "bo5")
        self.assertEqual(stats.game_context(3, 2, False), "base")
        self.assertEqual(stats.game_context(1, 1, False), "base")
        resid = {"kills": []}
        for i in range(3000):
            resid["kills"].append(((i,), 3.3, 3.0, "2026-05-01T00:00:00Z", "base"))      # the base runs 10% hot
            resid["kills"].append(((i,), 2.97, 3.0, "2026-05-01T00:00:00Z", "dec3"))     # deciders 10% under it
            resid["kills"].append(((i,), 3.96, 3.0, "2026-05-01T00:00:00Z", "inter"))    # internationals 20% over
            resid["kills"].append(((i,), 9.0, 3.0, "2025-01-01T00:00:00Z", "bo5"))       # outside the window
        f = stats.fit_context_factors(resid, "2026-01-01T00:00:00Z", "2027-01-01T00:00:00Z")["kills"]
        self.assertEqual(f["base"], 1.0)                                              # never moves the base
        k = stats.CTX_K
        self.assertAlmostEqual(f["dec3"], (0.9 * 9000 + k) / (9000 + k), places=3)
        self.assertAlmostEqual(f["inter"], (1.2 * 9000 + k) / (9000 + k), places=3)
        self.assertEqual(f["bo5"], 1.0)                                               # no data: 1
        thin = stats.fit_context_factors({"kills": [((1,), 3.3, 3.0, "2026-05-01T00:00:00Z", "base"),
                                                    ((1,), 6.0, 3.0, "2026-05-01T00:00:00Z", "dec3")]},
                                         "2026-01-01T00:00:00Z", "2027-01-01T00:00:00Z")["kills"]
        self.assertLess(thin["dec3"], 1.01)                                           # shrunk to 1

    def test_series_values_and_hits(self):
        rows = [{"series_id": "s9", "game_number": 1, "kills": 5, "date": "2026-11-01T10:00:00Z", "opponent": "B"},
                {"series_id": "s9", "game_number": 2, "kills": 7, "date": "2026-11-01T11:00:00Z", "opponent": "B"},
                {"series_id": "s9", "game_number": 3, "kills": 4, "date": "2026-11-01T12:00:00Z", "opponent": "B"},
                {"series_id": "s8", "game_number": 1, "kills": 3, "date": "2026-10-01T10:00:00Z", "opponent": "C"}]
        self.assertEqual([v["value"] for v in stats.series_values(rows, "kills_m12")], [12])
        self.assertEqual([v["value"] for v in stats.series_values(rows, "kills_m3")], [4])
        self.assertEqual([v["value"] for v in stats.series_values(rows, "kills_m1")], [5, 3])
        self.assertEqual([v["value"] for v in stats.baseline_values(rows, "kills_m1")], [5, 7, 4, 3])
        h = stats.hits(rows, "kills_m12", 11.5)
        self.assertEqual((h["n"], h["over"], h["rate"]), (1, 1, 1.0))
        self.assertTrue(stats.is_junk("LoL Classic Showmatch", None))
        self.assertFalse(stats.is_junk("LoL Champions Korea", "LCK/2026 Season/Rounds 1-2"))


# ═════════════════════════════════════════════════════════════════════════════
PROF = {"stat": "kills", "pos": 3, "A_W": 4.5, "A_L": 1.8, "beta_W": 0.4, "beta_L": 1.1, "kappa_W": 0.9,
        "kappa_L": 0.9, "m_ref": stats.M_REF, "level": 1.1, "n": 120}
DUR = {"a": 3.47, "b": -0.15, "c": -0.1, "t": 0.2, "e3": 0.05,
       "resid_q": [-0.30, -0.17, -0.09, -0.03, 0.03, 0.09, 0.17, 0.30]}


def _mean(pmf):
    return sum(k * p for k, p in enumerate(pmf)) / sum(pmf)


def _var(pmf):
    m = _mean(pmf)
    return sum((k - m) ** 2 * p for k, p in enumerate(pmf)) / sum(pmf)


class Model(unittest.TestCase):
    def pm(self, **kw):
        base = dict(p_game=0.6, edge=0.15, duration=DUR, sigma_p=0.9, dispersion=1.3, frailty=0.03,
                    best_of=3, max_k=30, env=0.05, tempo=0.0)
        base.update(kw)
        return model.stat_pmfs(PROF, **base)

    def test_nb_matrix_is_core_odds(self):
        from core.odds import nb_pmf
        for mu, d in ((6.3, 1.25), (0.0, 1.4), (5.0, 1.0), (11.7, 2.1)):
            row = model._nb_matrix([mu], d, 40)[0]
            for k in (0, 1, 5, 12, 30, 40):
                self.assertAlmostEqual(row[k], nb_pmf(k, mu, d), places=12)

    def test_pmfs_sum_and_means(self):
        pm = self.pm()
        for k in ("game", "m12", "m3"):
            self.assertAlmostEqual(sum(pm[k]), 1.0, places=6)
        self.assertAlmostEqual(_mean(pm["m12"]), 2 * _mean(pm["game"]), places=4)
        bo1 = self.pm(best_of=1)
        self.assertIsNone(bo1["m12"])
        self.assertIsNone(bo1["m3"])
        self.assertEqual(bo1["p_decider"], 0.0)
        self.assertAlmostEqual(_mean(bo1["game"]), _mean(pm["game"]), places=9)

    def test_frailty_and_series_strength_widen_without_moving(self):
        base = self.pm(frailty=0.0, sigma_p=0.0)
        fr = self.pm(frailty=0.08, sigma_p=0.0)
        sg = self.pm(frailty=0.0, sigma_p=1.2)
        self.assertAlmostEqual(_mean(fr["m12"]), _mean(base["m12"]), places=3)
        self.assertAlmostEqual(_mean(sg["m12"]), _mean(base["m12"]), places=3)
        self.assertGreater(_var(fr["m12"]), _var(base["m12"]))
        self.assertGreater(_var(sg["m12"]), _var(base["m12"]))

    def test_map3_decider_and_bo5(self):
        fav = self.pm(p_game=0.8, sigma_p=0.9)
        self.assertLess(fav["p_win_decider"], 0.8)
        self.assertAlmostEqual(fav["p_decider"],
                               sum(w * 2 * p * (1 - p) for p, w in stats.logitnormal_nodes(0.8, 0.9)), places=9)
        bo5 = self.pm(p_game=0.8, sigma_p=0.9, best_of=5)
        self.assertAlmostEqual(_mean(bo5["m3"]), _mean(bo5["game"]), places=6)
        self.assertEqual(bo5["p_decider"], 1.0)

    def test_decider_factor_moves_map3_only(self):
        a = self.pm(factor3=1.0)
        b = self.pm(factor3=0.8)
        self.assertAlmostEqual(_mean(b["m3"]), 0.8 * _mean(a["m3"]), delta=0.02 * _mean(a["m3"]))
        self.assertAlmostEqual(_mean(b["m12"]), _mean(a["m12"]), places=9)
        self.assertAlmostEqual(_mean(b["game"]), _mean(a["game"]), places=9)
        c = self.pm(factor3=0.8, best_of=5)                  # a BO5's map 3 is no decider
        self.assertAlmostEqual(_mean(c["m3"]), _mean(self.pm(best_of=5)["m3"]), places=9)

    def test_environment_and_length(self):
        hot = self.pm(env=0.2)
        cold = self.pm(env=-0.2)
        self.assertGreater(_mean(hot["game"]), _mean(cold["game"]))
        long_ = model.stat_pmfs(PROF, p_game=0.5, edge=0.0, duration=dict(DUR, a=3.7), dispersion=1.3)
        short = model.stat_pmfs(PROF, p_game=0.5, edge=0.0, duration=dict(DUR, a=3.3), dispersion=1.3)
        self.assertGreater(_mean(long_["m12"]), _mean(short["m12"]))

    def test_price_lean_agrees_with_fair_line(self):
        rnd = random.Random(5)
        for _ in range(200):
            pm = self.pm(p_game=rnd.uniform(0.2, 0.8), edge=rnd.uniform(-0.3, 0.3))["m12"]
            line = rnd.choice([x + 0.5 for x in range(2, 16)] + [6.0, 8.0])
            pr = model.price(pm, "kills_m12", line, calib={})
            self.assertEqual(pr["lean"] == "OVER", pr["projection"] > line or
                             (pr["projection"] == line and pr["p_over_settled"] >= 0.5))
            self.assertEqual(pr["lean"] == "OVER", pr["p_over_settled"] >= 0.5)
            self.assertAlmostEqual(pr["p_over"] + pr["p_under"] + pr["p_push"], 1.0, places=3)
            if not float(line).is_integer():
                self.assertEqual(pr["p_push"], 0.0)

    def test_project_profile_and_errors(self):
        pr = model.project_profile(PROF, "kills_m12", 7.5, p_game=0.6, edge=0.1, duration=DUR, sigma_p=0.9)
        for k in ("projection", "mean", "p_over_settled", "lean", "confidence", "inputs", "model_version"):
            self.assertIn(k, pr)
        self.assertEqual(pr["model_version"], model.MODEL_VERSION)
        self.assertIn("kill_env", pr["inputs"])
        m1 = model.project_profile(PROF, "kills_m1", 3.5, p_game=0.6, edge=0.1, duration=DUR, best_of=1)
        self.assertEqual(m1["inputs"]["best_of"], 1)
        with self.assertRaises(ValueError):
            model.project_profile(PROF, "hs_m1", 3.5, p_game=0.6, edge=0.1, duration=DUR)
        with self.assertRaises(ValueError):
            model.project_profile(PROF, "kills_m3", 3.5, p_game=0.6, edge=0.1, duration=DUR, best_of=1)
        with self.assertRaises(ValueError):
            model.project_profile(PROF, "kills_m12", 7.5, p_game=0.6, edge=0.1, duration=DUR, best_of=1)
        self.assertEqual(model.calibrated(0.62, {}), 0.62)
        self.assertLess(model.calibrated(0.7, {"a": 0.0, "b": 0.5}), 0.7)

    def test_interface_hands_over_to_service(self):
        with mock.patch.object(service, "project", lambda *a, **k: {"ok": a}):
            self.assertEqual(model.project("Faker", "kills_m12", 7.5)["ok"][0], "Faker")
        with mock.patch.object(service, "project", mock.MagicMock(side_effect=RuntimeError("x"))):
            self.assertEqual(model.project("Faker", "kills_m12", 7.5), {})
        with mock.patch.object(service, "ready", lambda: True):
            self.assertTrue(model.ready())
        self.assertTrue(set(model.LIVE_MARKETS) <= set(model.MARKETS))
        self.assertEqual(service.MARKETS, model.MARKETS)
        from src.books.schema import MARKETS as BOOK
        self.assertTrue(set(model.MARKETS) <= set(BOOK))                    # the books layer's keys


# ═════════════════════════════════════════════════════════════════════════════
NOW = _dt.datetime(2026, 9, 1, 12, 0, tzinfo=_dt.timezone.utc)
ROLES = ("top", "jungle", "mid", "bot", "support")


def synthetic_league(seed: int = 1, days: int = 90, start: _dt.datetime = None):
    """Two leagues of four teams (one bloodier), five players a team, one
    best-of-three a day in each league; rows built through the store's own
    derivation (store.player_game_rows, store.series_state)."""
    rnd = random.Random(seed)
    leagues = {"HOT": ["H1", "H2", "H3", "H4"], "COLD": ["C1", "C2", "C3", "C4"]}
    strength = {"H1": 0.68, "H2": 0.55, "H3": 0.45, "H4": 0.32, "C1": 0.7, "C2": 0.52, "C3": 0.48, "C4": 0.3}
    blood = {"HOT": 1.3, "COLD": 0.85}
    roster = {t: [f"{t}{r[:3].upper()}" for r in ROLES] for lg in leagues.values() for t in lg}
    players = [{"id": p, "name": p, "team": t, "games": 0} for t, ps in roster.items() for p in ps]
    games, pg, series = [], [], []
    t0 = (start or (NOW - _dt.timedelta(days=days)))
    for day in range(days):
        for lg, teams in leagues.items():
            a, b = rnd.sample(teams, 2)
            wins, sgames, gn = {a: 0, b: 0}, [], 0
            sid = f"{lg}/{day}"
            while max(wins.values()) < 2:
                gn += 1
                a_won = rnd.random() < strength[a] / (strength[a] + strength[b])
                w = a if a_won else b
                wins[w] += 1
                dur = rnd.uniform(25, 40)
                st = t0 + _dt.timedelta(days=day, hours=(0 if lg == "HOT" else 6) + gn)
                g = {"id": f"{sid}_{gn}", "series_id": sid, "game_number": gn, "start": _iso(st),
                     "duration_min": dur, "team1": a if gn % 2 else b, "team2": b if gn % 2 else a,
                     "winner_team": w, "league": lg, "tier": 1, "international": 0, "overview_page": lg}
                raw = []
                f = dur / 32.0 * blood[lg]
                for team in (a, b):
                    won = team == w
                    for i, p in enumerate(roster[team]):
                        raw.append({"player": p, "name": p, "team": team, "opponent": b if team == a else a,
                                    "role": ROLES[i], "pos": i + 1, "won": 1 if won else 0, "champion": "X",
                                    "kills": _poisson(rnd, [2.5, 2.5, 3.5, 4.0, 0.6][i] * (1.5 if won else 0.6) * f),
                                    "deaths": _poisson(rnd, [2.5, 2.5, 2.5, 2.5, 2.8][i] * (0.6 if won else 1.4) * f),
                                    "assists": _poisson(rnd, [4, 7, 5, 5, 9][i] * (1.5 if won else 0.6) * f)})
                g["team1_kills"] = sum(r["kills"] for r in raw if r["team"] == g["team1"])
                g["team2_kills"] = sum(r["kills"] for r in raw if r["team"] == g["team2"])
                pg.extend(store.player_game_rows(g, raw))
                games.append(g)
                sgames.append(g)
            stt = store.series_state(sgames, {"best_of": 3})
            series.append({"id": sid, "sched_start": sgames[0]["start"], **stt})
    return pg, games, series, {}, players


class Interface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pg, games, series, teams, players = synthetic_league()
        up = {"id": "HOT/next", "team1": "H1", "team2": "H4", "best_of": 5, "league": "HOT", "tier": 1,
              "sched_start": _iso(NOW + _dt.timedelta(days=1))}
        cls.ctx = service.build_context(pg, games, series + [up], {"H1": {"short": "HONE"}}, players, now=NOW)

    def test_project_interface(self):
        p = service.project_ctx(self.ctx, "H1MID", "kills_m12", 8.5, opponent="H4")
        for k in ("sport", "player", "player_id", "team", "opponent", "market", "line", "projection",
                  "projection_mean", "p_over", "p_under", "p_push", "lean", "edge", "confidence",
                  "model_version", "drivers", "games"):
            self.assertIn(k, p)
        self.assertEqual((p["sport"], p["player_id"], p["team"], p["opponent"]), ("lol", "H1MID", "H1", "H4"))
        self.assertEqual(p["lean"] == "OVER", p["projection"] > 8.5)
        self.assertTrue(p["drivers"]["opponent_matched"])
        self.assertEqual(p["drivers"]["position"], 3)
        self.assertLessEqual(len(p["games"]), 20)
        sup = service.project_ctx(self.ctx, "H1SUP", "kills_m12", 8.5, opponent="H4")
        self.assertLess(sup["projection"], p["projection"])                 # a support kills less
        sup_a = service.project_ctx(self.ctx, "H1SUP", "assists_m12", 8.5, opponent="H4")
        top_a = service.project_ctx(self.ctx, "H1TOP", "assists_m12", 8.5, opponent="H4")
        self.assertGreater(sup_a["projection_mean"], top_a["projection_mean"])   # and assists more
        weak = service.project_ctx(self.ctx, "H4MID", "kills_m12", 8.5, opponent="H1")
        self.assertGreater(p["drivers"]["p_game"], 0.5)
        self.assertLess(weak["drivers"]["p_game"], 0.5)
        hot = service.project_ctx(self.ctx, "H2MID", "kills_m12", 8.5, opponent="H3")
        cold = service.project_ctx(self.ctx, "C2MID", "kills_m12", 8.5, opponent="C3")
        self.assertGreater(hot["drivers"]["kill_env"], cold["drivers"]["kill_env"])
        self.assertGreater(hot["projection_mean"], cold["projection_mean"])
        no_line = service.project_ctx(self.ctx, "H1MID", "kills_m12", None, opponent="H4")
        self.assertNotIn("lean", no_line)
        self.assertIsNone(no_line["line"])

    def test_format_from_the_schedule(self):
        start = _iso(NOW + _dt.timedelta(days=1, hours=2))
        self.assertEqual(service.series_type_for(self.ctx, "H1", "H4", start), 5)
        self.assertIsNone(service.series_type_for(self.ctx, "H1", "H2", start))
        m3 = service.project_ctx(self.ctx, "H1MID", "kills_m3", 3.5, opponent="H4", start=start)
        self.assertEqual((m3["drivers"]["best_of"], m3["drivers"]["p_decider"]), (5, 1.0))
        m3b = service.project_ctx(self.ctx, "H1MID", "kills_m3", 3.5, opponent="H2")
        self.assertEqual(m3b["drivers"]["best_of"], 3)
        self.assertTrue(0 < m3b["drivers"]["p_decider"] < 1)

    def test_cannot_price(self):
        self.assertEqual(service.project_ctx(self.ctx, "Nobody", "kills_m12", 8.5), {})
        self.assertEqual(service.project_ctx(self.ctx, "H1MID", "fantasy_m12", 40.5), {})
        self.assertEqual(service.project_ctx(self.ctx, "H1MID", "kills_m3", 3.5, series_type=1), {})
        self.assertEqual(service.project_ctx(self.ctx, "H1MID", "kills_m12", 8.5, series_type=1), {})
        self.assertTrue(service.project_ctx(self.ctx, "H1MID", "kills_m1", 3.5, series_type=1))
        self.assertEqual(service.project_ctx(None, "H1MID", "kills_m12", 8.5), {})
        unmatched = service.project_ctx(self.ctx, "H1MID", "kills_m12", 8.5, opponent="Nobody FC")
        self.assertFalse(unmatched["drivers"]["opponent_matched"])
        later = dict(self.ctx, now=_iso(NOW + _dt.timedelta(days=200)))
        self.assertEqual(service.project_ctx(later, "H1MID", "kills_m12", 8.5), {})      # stale player
        offseason = dict(self.ctx, now=_iso(NOW + _dt.timedelta(days=100)))
        self.assertTrue(service.project_ctx(offseason, "H1MID", "kills_m12", 8.5))       # spans the off-season

    def test_deaths_follow_strength(self):
        d_strong = service.project_ctx(self.ctx, "H1SUP", "deaths_m12", 5.5, opponent="H4")
        d_weak = service.project_ctx(self.ctx, "H4SUP", "deaths_m12", 5.5, opponent="H1")
        self.assertGreater(d_weak["projection_mean"], d_strong["projection_mean"])

    def test_board_search_log_display(self):
        with mock.patch.object(service, "context", lambda force=False: self.ctx):
            board = service.price_board([{"player": "H1MID", "player_key": "h1mid", "market": "kills_m12",
                                          "line": 8.5, "opponent": "H4"},
                                         {"player": "Nobody", "player_key": "nobody", "market": "kills_m12",
                                          "line": 8.5},
                                         {"player": "H1MID", "player_key": "h1mid", "market": "hs_m1", "line": 3.5}])
            self.assertEqual(set(board), {("h1mid", "kills_m12")})
            ours = board[("h1mid", "kills_m12")]
            for k in ("projection", "line", "lean", "confidence", "edge", "p_over", "model_version", "prop"):
                self.assertIn(k, ours)
            self.assertEqual(ours["position"], "Mid")
            self.assertEqual(service.search("h1m")[0]["name"], "H1MID")
            log_ = service.player_log("H1MID")
            self.assertTrue(log_ and {"date", "opponent", "kills", "assists", "deaths", "kills_map1",
                                      "kills_map3"} <= set(log_[0]))
            p = service.project("H1MID", "kills_m12", 8.5, opponent="H4")
            shown = service.display_drivers("kills_m12", p["drivers"])
            self.assertEqual(shown["Position"], "Mid")
            self.assertIn("Kills per game on a win", shown)
            self.assertIn("Kill tempo (both teams, per minute)", shown)
            m3 = service.display_drivers("kills_m3", service.project("H1MID", "kills_m3", 3.5)["drivers"])
            self.assertNotIn("Chance of a map 3", m3)
            via_model = model.project("H1MID", "kills_m12", 8.5, opponent="H4")
            self.assertEqual(via_model["projection"], p["projection"])
        with mock.patch.object(service, "context", mock.MagicMock(side_effect=RuntimeError("down"))):
            self.assertEqual(service.project("H1MID", "kills_m12", 8.5), {})
            self.assertEqual(service.price_board([{"player": "H1MID", "market": "kills_m12", "line": 8.5}]), {})
            self.assertEqual(service.search("h"), [])
            self.assertEqual(service.player_log("H1MID"), [])

    def test_ready_hides_the_off_season(self):
        asked = []

        def stamp_now(tier=None):
            asked.append(tier)
            return 10, _iso(_dt.datetime.now(_dt.timezone.utc))
        with mock.patch.dict(service._ready_memo, {"at": 0.0, "ok": False}):
            with mock.patch.object(store, "ready", lambda: True), mock.patch.object(store, "stamp", stamp_now):
                self.assertTrue(service.ready())
        self.assertEqual(asked, [1])                                         # tier-1 games only
        with mock.patch.dict(service._ready_memo, {"at": 0.0, "ok": True}):
            old = _iso(_dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=service.READY_MAX_AGE_D + 2))
            with mock.patch.object(store, "ready", lambda: True), \
                    mock.patch.object(store, "stamp", lambda tier=None: (10, old)):
                self.assertFalse(service.ready())                            # the off-season: no recent game
        with mock.patch.dict(service._ready_memo, {"at": 0.0, "ok": True}):
            with mock.patch.object(store, "ready", lambda: False), mock.patch.object(store, "init", lambda: None), \
                    mock.patch.object(store, "stamp", lambda tier=None: (0, None)):
                self.assertFalse(service.ready())
        self.assertEqual(service.SPORT, "lol")

    def test_stamp_by_tier(self):
        self.assertIsNotNone(store.init("sqlite://"))
        with store._Session() as s:
            s.query(store.TABLES["games"]).delete()
            s.commit()
        store.save_games([{"id": "a", "start": "2026-11-14T20:00:00Z", "tier": 1},
                          {"id": "b", "start": "2026-11-21T19:56:00Z", "tier": 2}])
        self.assertEqual(store.stamp(), (2, "2026-11-21T19:56:00Z"))
        self.assertEqual(store.stamp(tier=1), (1, "2026-11-14T20:00:00Z"))   # a tier-2 cup does not count


# ═════════════════════════════════════════════════════════════════════════════
class BacktestHelpers(unittest.TestCase):
    def test_proxy_lines(self):
        self.assertEqual(backtest.half(7.0), 7.5)
        self.assertEqual(backtest.half(7.99), 7.5)
        self.assertEqual(backtest.proxy_line(7.2, 9.0, "l10"), 7.5)
        self.assertEqual(backtest.proxy_line(7.2, 9.0, "blend"), 8.5)
        self.assertEqual(backtest.proxy_line(7.2, 9.0, "szn"), 9.5)

    def _rows(self, n, start="2025-06-01", seed=2):
        rnd = random.Random(seed)
        d0 = _dt.date.fromisoformat(start)
        out = []
        for i in range(n):
            d = d0 + _dt.timedelta(days=i % 70)
            p = rnd.uniform(0.52, 0.9)
            hit = rnd.random() < 0.5 + (p - 0.5) / 2
            out.append({"start": d.isoformat() + "T12:00:00Z", "market": "kills_m12", "rule": "l10", "line": 7.5,
                        "lean": "OVER", "p_lean": p, "p_over": p, "actual": 9 if hit else 6, "proj": 8.0,
                        "mean": 8.2, "l10avg": 7.8, "szn": 7.9, "l10_over": 6, "l10_under": 4, "l10_n": 10, "tier": 1})
        return out

    def test_calibration_walk_uses_only_earlier_weeks(self):
        rows = self._rows(3000)
        cal = backtest.calibrate_walk(rows, 28)
        first_week = min(r["start"] for r in rows)[:10]
        wk0 = [r for r in cal if r["start"][:10] == first_week]
        self.assertTrue(all(r["p_lean"] == r["p_lean_raw"] for r in wk0))
        late = [r for r in cal if r.get("cal_b") is not None]
        self.assertTrue(late and all(r["cal_b"] < 1.0 for r in late))
        stated = sum(r["p_lean"] for r in late) / len(late)
        real = sum(1 for r in late if r["actual"] > r["line"]) / len(late)
        self.assertAlmostEqual(stated, real, delta=0.03)

    def test_summarize_criteria_and_one_sided(self):
        rows = self._rows(800)
        s = backtest.summarize(rows)
        self.assertEqual(s["n"], 800)
        self.assertEqual(set(s["criteria"]), {"mae", "hit", "slope", "brier"})
        self.assertEqual(s["pass"], all(s["criteria"].values()))
        self.assertTrue(s["one_sided"])                                        # every lean is OVER
        self.assertIn("beats_naive_side", s)
        self.assertEqual(backtest.summarize([]), {"n": 0})

    def test_walk_on_a_synthetic_league_without_look_ahead(self):
        pg, games, series, _, _ = synthetic_league(seed=4, days=120,
                                                   start=_dt.datetime(2024, 10, 1, tzinfo=_dt.timezone.utc))
        P = backtest.Prepared({"games": games, "pg": pg, "series": series})
        res = backtest.walk(P, start="2024-12-15", log_every=0)
        rows = res["rows"]
        self.assertTrue(rows)
        self.assertEqual({r["market"] for r in rows}, set(backtest.MARKETS))
        for r in rows[:400]:
            cut = backtest._epoch(r["start"])
            prior = P.prior(r["player_id"], cut, r["series_id"])
            self.assertTrue(all(x["start_time"] < cut and x["series_id"] != r["series_id"] for x in prior))
            self.assertEqual(r["n_prior"], len(prior))
        rep = backtest.report(rows, None, tier=1)
        self.assertIn("verdict", rep["markets"]["kills_m12"]["l10"])
        mids = [r for r in rows if r["market"] == "kills_m12" and r["pos"] == 3 and r["rule"] == "l10"]
        sups = [r for r in rows if r["market"] == "kills_m12" and r["pos"] == 5 and r["rule"] == "l10"]
        self.assertGreater(sum(r["mean"] for r in mids) / len(mids), sum(r["mean"] for r in sups) / len(sups))


if __name__ == "__main__":
    unittest.main()
