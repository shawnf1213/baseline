"""Dota 2 player-prop model (docs/models/INTERFACE.md) — offline tests.

Pins:
  * the OpenDota parsers on saved, trimmed real payloads (tests/fixtures/dota2:
    one tier-2 best-of-three that went 2-1, its 30 player rows, the pro names,
    the teams, a match detail, a proMatches page), the anonymous-account
    guard, and a client that never raises and keeps a daily budget;
  * the store against in-memory SQLite: games and players written, re-written
    without duplicates, a re-listed game keeping players_loaded, farm rank and
    position per team-game, series numbering and completeness, junk leagues,
    the shadow log unique and graded (VOID for an unplayed map 3);
  * the stats: positions from farm and lanes, the count curve recovering a
    known length / rating elasticity, shrinkage and the won/lost split, the
    walk-forward Elo, the series-strength nodes keeping the marginal, the
    duration and dispersion fits recovering known values, series values;
  * the model: the NB is core.odds', pmfs sum to one, maps 1-2 mean = twice a
    game's, the frailty and the series strength widen the sum without moving
    its mean, map 3 is priced as a decider, the lean agrees with the fair line;
  * the interface: project / price_board / search / player_log on a context
    built from fixture rows, {} where it cannot price, display_drivers;
  * the name join and the backtest helpers.

    cd backend && py -3 -m unittest tests.test_esports_dota2 -v

No network and no Postgres.
"""
import datetime as _dt
import json
import math
import os
import random
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from esports.dota2 import backtest, client, lines, model, service, stats, store  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "dota2")


def fx(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as fh:
        return json.load(fh)


def fixture_games():
    lg = {"tier": "professional"}
    return [client.parse_game({**r, **lg}) for r in fx("explorer_games.json")["rows"]]


def fixture_players():
    return [client.parse_player(r) for r in fx("explorer_players.json")["rows"]]


# ═════════════════════════════════════════════════════════════════════════════
class ClientParsers(unittest.TestCase):
    def test_parse_game(self):
        g = fixture_games()[0]
        self.assertEqual((g["id"], g["series_id"], g["series_type"]), (9084111096, 1166714, 1))
        self.assertEqual((g["radiant_team_id"], g["dire_team_id"], g["radiant_win"]), (10291652, 2576071, 0))
        self.assertEqual((g["radiant_score"], g["dire_score"], g["duration"]), (26, 49, 3197))
        self.assertEqual(g["start"], client.iso(1794304939))
        self.assertEqual(client.epoch(g["start"]), 1794304939)
        self.assertEqual(g["league_name"], "1win Essence III")

    def test_parse_player_and_slots(self):
        ps = fixture_players()
        self.assertEqual(len(ps), 30)
        p = next(x for x in ps if x["player_slot"] == 0)
        self.assertEqual(p["is_radiant"], 1)
        q = next(x for x in ps if x["player_slot"] == 128)
        self.assertEqual(q["is_radiant"], 0)
        for r in ps:
            for k in ("kills", "deaths", "assists", "gpm", "net_worth"):
                self.assertIsInstance(r[k], int)
        self.assertIsNone(client.parse_player({"account_id": 4294967295, "player_slot": 1})["account_id"])
        self.assertIsNone(client.parse_player({"account_id": 0, "player_slot": 1})["account_id"])

    def test_parse_detail(self):
        d = client.parse_detail(fx("match_detail.json"))
        self.assertEqual(d["game"]["id"], 9084111096)
        self.assertEqual(d["game"]["tier"], "professional")
        self.assertEqual(len(d["players"]), 10)
        self.assertEqual({t["id"] for t in d["teams"]}, {10291652, 2576071})
        pm = [client.parse_game(r) for r in fx("pro_matches.json")]
        self.assertTrue(all(g["id"] and g["start"] for g in pm))

    def test_get_never_raises_and_budget(self):
        from src.books import http as H

        def boom(*a, **k):
            raise H.Unavailable("x")
        with mock.patch.object(H, "get_json", boom):
            self.assertIsNone(client._get("/proMatches"))
        with mock.patch.object(H, "get_json", lambda *a, **k: {"err": "Query read timeout"}):
            self.assertIsNone(client.explorer("select 1"))
        with mock.patch.object(H, "get_json", lambda *a, **k: {"rows": [{"a": 1}]}):
            self.assertEqual(client.explorer("select 1"), [{"a": 1}])
            with mock.patch.object(client, "DAILY_CAP", 0):
                with mock.patch.dict(client._budget, {"day": None, "used": 0}):
                    self.assertIsNone(client.explorer("select 1"))
        with mock.patch.object(H, "get_json", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("bug"))):
            self.assertIsNone(client._get("/x"))

    def test_player_rows_query_is_by_id(self):
        seen = []

        def fake(sql):
            seen.append(sql)
            return []
        with mock.patch.object(client, "explorer", fake):
            self.assertEqual(client.player_rows([3, 1, 2, 2]), [])
        self.assertIn("pm.match_id in (1,2,3)", seen[0])
        self.assertEqual(client.player_rows([]), [])


# ═════════════════════════════════════════════════════════════════════════════
class Store(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(store.init("sqlite://"))
        for cls in store.TABLES.values():
            with store._Session() as s:
                s.query(cls).delete()
                s.commit()
        self.games = fixture_games()
        store.save_leagues(self.games)
        store.save_games(self.games)
        self.rep = store.save_players(self.games, fixture_players())
        store.rebuild_series({g["series_id"] for g in self.games})

    def test_counts_and_idempotent(self):
        self.assertEqual(self.rep, {"player_rows": 30, "games_loaded": 3, "games_missing": 0})
        c = store.counts()
        self.assertEqual((c["games"], c["player_games"], c["series"]), (3, 30, 1))
        store.save_games(self.games)                       # re-listed: no duplicates, players_loaded kept
        store.save_players(self.games, fixture_players())
        c = store.counts()
        self.assertEqual((c["games"], c["player_games"]), (3, 30))
        self.assertTrue(all(g["players_loaded"] == 1 for g in store.rows("games")))
        self.assertTrue(all(g["attempts"] == 2 for g in store.rows("games")))

    def test_player_rows_derived(self):
        rows = store.player_games()
        g1 = [r for r in rows if r["match_id"] == 9084111096]
        self.assertEqual(len(g1), 10)
        for team in {r["team_id"] for r in g1}:
            side = [r for r in g1 if r["team_id"] == team]
            self.assertEqual(sorted(r["farm_rank"] for r in side), [1, 2, 3, 4, 5])
            self.assertEqual(sorted(r["pos_game"] for r in side), [1, 2, 3, 4, 5])
            self.assertEqual(len({r["won"] for r in side}), 1)
            self.assertEqual(len({r["opponent_id"] for r in side}), 1)
        dire = [r for r in g1 if r["team_id"] == 2576071]
        self.assertTrue(all(r["won"] == 1 and r["team_kills"] == 49 and r["opp_kills"] == 26 for r in dire))
        top = max(dire, key=lambda r: r["gpm"])
        self.assertEqual(top["farm_rank"], 1)

    def test_series_numbering(self):
        s = store.rows("series")[0]
        self.assertEqual((s["series_type"], s["games"], s["complete"]), (1, 3, 1))
        self.assertEqual(sorted((s["team1_wins"], s["team2_wins"])), [1, 2])
        nums = {g["id"]: g["game_number"] for g in store.rows("games")}
        self.assertEqual(nums, {9084111096: 1, 9084182133: 2, 9084256746: 3})
        self.assertTrue(all(r["game_number"] == nums[r["match_id"]] for r in store.player_games()))
        # a BO3 missing its decider is incomplete; a 2-0 is complete
        st = store.series_state(store.rows("games")[:2])
        self.assertEqual(st["complete"], 0)

    def test_series_state_rules(self):
        def g(i, t, rw, rad=1, dire=2, st=1, dur=2400):
            return {"id": i, "start_time": t, "start": client.iso(t), "series_type": st, "radiant_team_id": rad,
                    "dire_team_id": dire, "radiant_win": rw, "duration": dur}
        sweep = [g(1, 0, 1), g(2, 4000, 0, rad=2, dire=1)]
        self.assertEqual(store.series_state(sweep)["complete"], 1)
        late = [g(1, 0, 1), g(2, 2400 + 200 * 60, 0, rad=2, dire=1)]            # a 200-minute break
        self.assertEqual(store.series_state(late)["complete"], 0)
        bo2 = [g(1, 0, 1, st=3), g(2, 4000, 1, st=3)]
        self.assertEqual(store.series_state(bo2)["complete"], 1)
        twoone_bad = [g(1, 0, 1), g(2, 4000, 1), g(3, 8000, 0)]                 # 2-0 then a third game
        self.assertEqual(store.series_state(twoone_bad)["complete"], 0)

    def test_junk_leagues(self):
        self.assertTrue(store.is_junk_league("BetBoom Streamers Battle 13", 58, 22))
        self.assertTrue(store.is_junk_league("护鼠宝", 94, 1))
        self.assertFalse(store.is_junk_league("BLAST SLAM IX", 56, 24))
        self.assertFalse(store.is_junk_league("Party To Play league", 149, 149))
        store.refresh_leagues()
        self.assertEqual(store.leagues()[20486]["junk"], 0)

    def test_stamp_and_fetch(self):
        n, newest = store.stamp()
        self.assertEqual(n, 3)
        self.assertEqual(newest, max(g["start"] for g in self.games))
        rows = store.fetch("player_games", ("account_id", "kills"))
        self.assertEqual(len(rows), 30)
        self.assertEqual(set(rows[0]), {"account_id", "kills"})

    def test_shadow_unique_graded_void(self):
        row = {"slate_date": "2026-11-24", "book": "underdog", "player": "Malik", "player_key": "malik",
               "market": "kills_m3", "line": 4.5, "lean": "OVER", "model_version": model.MODEL_VERSION,
               "inputs": {"x": 1}}
        self.assertEqual(store.log_shadow([row, dict(row)]), 1)
        sid = store.shadow_rows()[0]["id"]
        self.assertTrue(store.grade_shadow(sid, None, void=True))
        self.assertEqual(store.shadow_rows()[0]["result"], "VOID")
        self.assertTrue(store.grade_shadow(sid, 6))
        self.assertEqual(store.shadow_rows()[0]["result"], "W")

    def test_no_engine_degrades(self):
        with mock.patch.object(store, "_Session", None):
            self.assertEqual(store.rows("games"), [])
            self.assertEqual(store.upsert("games", [{"id": 1}]), 0)
            self.assertEqual(store.stamp(), (0, None))
            self.assertEqual(store.fetch("games"), [])
            self.assertEqual(store.log_shadow([{"a": 1}]), 0)


# ═════════════════════════════════════════════════════════════════════════════
class NameJoin(unittest.TestCase):
    PLAYERS = [{"id": 1, "name": "Yatoro", "team_id": 7119388, "team_name": "Team Spirit", "team_tag": "TSpirit"},
               {"id": 2, "name": "Yatoro", "team_id": 9781350, "team_name": "God Hand", "team_tag": "GH"},
               {"id": 3, "name": "Satanic", "team_id": 9824702, "team_name": "PARIVISION", "team_tag": "PV"},
               {"id": 4, "name": "Ame", "team_id": 8261500, "team_name": "Xtreme Gaming", "team_tag": "XG"},
               {"id": 5, "name": "Twin", "team_id": 11}, {"id": 6, "name": "Twin", "team_id": 12},
               {"id": 7, "name": "m1CKe", "team_id": 2163}]
    TEAMS = {7119388: {"name": "Team Spirit", "tag": "TSpirit"}, 9824702: {"name": "PARIVISION", "tag": "PV"},
             8261500: {"name": "Xtreme Gaming", "tag": "XG"}, 2163: {"name": "Team Liquid", "tag": "Liquid"},
             11: {"name": "Alpha", "tag": "A"}, 12: {"name": "Bravo", "tag": "B"},
             99: {"name": "Team Liquid", "tag": "TL"}}

    def idx(self, games=None):
        return lines.build_index(self.PLAYERS, games)

    def test_copycats_are_dropped_by_games(self):
        ix = self.idx({1: 300, 3: 120, 4: 80, 5: 40, 6: 35, 7: 90})       # account 2 never played
        self.assertEqual(lines.resolve("Yatoro", None, ix, self.TEAMS)["id"], 1)
        self.assertEqual(lines.resolve("SATANIC", None, ix, self.TEAMS)["id"], 3)
        self.assertEqual(lines.resolve("m1cke", None, ix, self.TEAMS)["id"], 7)
        self.assertEqual(lines.resolve("m1CKe", None, ix, self.TEAMS)["id"], 7)

    def test_ambiguity(self):
        ix = self.idx({1: 300, 2: 280, 5: 40, 6: 35})
        self.assertIsNone(lines.resolve("Yatoro", None, ix, self.TEAMS))             # two real-looking accounts
        self.assertEqual(lines.resolve("Yatoro", "Team Spirit", ix, self.TEAMS)["id"], 1)
        self.assertIsNone(lines.resolve("Twin", None, ix, self.TEAMS))
        self.assertEqual(lines.resolve("Twin", "Bravo", ix, self.TEAMS)["id"], 6)
        ix2 = self.idx({1: 300, 2: 20})
        self.assertEqual(lines.resolve("Yatoro", None, ix2, self.TEAMS)["id"], 1)    # 15x the games
        self.assertIsNone(lines.resolve("Yatoro + Collapse", None, ix, self.TEAMS))  # combos never join
        self.assertIsNone(lines.resolve("", None, ix, self.TEAMS))

    def test_team_ids(self):
        self.assertEqual(lines.team_id_for("Team Spirit", self.TEAMS), 7119388)
        self.assertEqual(lines.team_id_for("PV", self.TEAMS), 9824702)
        self.assertEqual(lines.team_id_for("Xtreme", self.TEAMS), 8261500)
        self.assertIsNone(lines.team_id_for("Team Liquid", self.TEAMS))              # two teams of that name
        self.assertEqual(lines.team_id_for("Team Liquid", self.TEAMS, active={2163}), 2163)
        self.assertIsNone(lines.team_id_for("Nobody", self.TEAMS))
        self.assertIsNone(lines.team_id_for(None, self.TEAMS))

    def test_fetch_lines_keeps_dota_and_isolates_failures(self):
        from src.books.schema import Offer
        good = mock.MagicMock(SPORTS=("dota2",), fetch=lambda s: [
            Offer(book="underdog", sport="dota2", market="kills_m12", player="Ame", line=12.5, over=-110),
            Offer(book="underdog", sport="dota2", market="fantasy_m12", player="Ame", line=40.5, over=-110)])
        bad = mock.MagicMock(SPORTS=("dota2",), fetch=mock.MagicMock(side_effect=RuntimeError("down")))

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
class FakeElo:
    """Fixed ratings for the duration fit tests."""
    def __init__(self, ratings):
        self.r = ratings

    def at(self, team, iso=None):
        return self.r.get(team, 1500.0)


def _poisson(rnd, lam):
    if lam <= 0:
        return 0
    if lam > 50:
        return max(0, int(round(rnd.gauss(lam, lam ** 0.5))))
    L, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rnd.random()
        if p <= L:
            return k
        k += 1


class Stats(unittest.TestCase):
    def test_game_positions_lanes_and_farm(self):
        team = [{"account_id": 1, "gpm": 700, "lane_role": 1, "player_slot": 0},
                {"account_id": 2, "gpm": 650, "lane_role": 2, "player_slot": 1},
                {"account_id": 3, "gpm": 520, "lane_role": 3, "player_slot": 2},
                {"account_id": 4, "gpm": 330, "lane_role": 3, "player_slot": 3},
                {"account_id": 5, "gpm": 300, "lane_role": 1, "player_slot": 4}]
        pos = store.game_positions(team)
        self.assertEqual({k: v[1] for k, v in pos.items()}, {1: 1, 2: 2, 3: 3, 4: 4, 5: 5})
        team[1]["gpm"] = 900                                   # mid out-farms the carry: still position 2
        pos = store.game_positions(team)
        self.assertEqual((pos[2], pos[1][1]), ((1, 2), 1))
        for r in team:
            r["lane_role"] = None                              # unparsed: the farm order stands in
        pos = store.game_positions(team)
        self.assertEqual(sorted(v[1] for v in pos.values()), [1, 2, 3, 4, 5])
        self.assertEqual(pos[2][1], 1)

    def test_position_mode(self):
        rows = [{"pos_game": 2}] * 6 + [{"pos_game": 1}] * 4
        self.assertEqual(stats.position(rows)["pos"], 2)
        self.assertEqual(stats.position([{"pos_game": 4}, {"pos_game": 5}])["pos"], 4)      # tie: the lower
        self.assertIsNone(stats.position([])["pos"])

    def test_count_curve_recovers_elasticities(self):
        A, beta, kappa = 6.0, 0.55, -0.4
        b = {}
        for m in range(18, 70, 2):
            for mr in (-0.2, 0.0, 0.2, 0.4, 0.6):
                b[(m, mr)] = [10.0 * A * (m / stats.M_REF) ** beta * math.exp(kappa * mr), 10.0]
        fit = stats.fit_count_curve(b)
        self.assertAlmostEqual(fit["A"], A, places=4)
        self.assertAlmostEqual(fit["beta"], beta, places=4)
        self.assertAlmostEqual(fit["kappa"], kappa, places=4)
        b2 = {(m, 0.0): v for (m, mr), v in b.items() if mr == 0.0}          # no rating spread: (A, beta) only
        fit2 = stats.fit_count_curve(b2)
        self.assertAlmostEqual(fit2["beta"], beta, places=4)
        self.assertEqual(fit2["kappa"], 0.0)

    def test_rate_profile_level_and_split(self):
        refs = {"m_ref": stats.M_REF, 1: {"kills": {"W": {"A": 10.0, "beta": 0.5, "kappa": 0.0},
                                                    "L": {"A": 4.0, "beta": 1.6, "kappa": 0.0}}}}
        rows = [{"won": 1, "duration": 34 * 60, "kills": 20, "pos_game": 1, "tier": "professional"}
                for _ in range(60)]
        prof = stats.rate_profile(rows, "kills", refs, pos=1, half_life=None, k_level=8, k_split=12)
        self.assertAlmostEqual(prof["level"], (60 * 20 + 8 * 10) / (60 * 10 + 8 * 10), places=6)
        self.assertGreater(prof["A_W"], 18.0)
        self.assertAlmostEqual(prof["A_L"], 4.0 * prof["level"], places=6)       # no losses: his level
        self.assertAlmostEqual(stats.game_mean(prof, False, 34.0), prof["A_L"], places=9)
        self.assertAlmostEqual(stats.game_mean(prof, True, 68.0), prof["A_W"] * 2 ** 0.5, places=9)
        thin = stats.rate_profile(rows[:2], "kills", refs, pos=1, half_life=None)
        self.assertLess(thin["level"], prof["level"])                           # a thin sample shrinks harder

    def test_elo_book(self):
        games = [{"id": 1, "start": "2026-01-01T10:00:00Z", "radiant_team_id": 1, "dire_team_id": 2, "radiant_win": 1},
                 {"id": 2, "start": "2026-01-01T11:00:00Z", "radiant_team_id": 2, "dire_team_id": 1, "radiant_win": 0}]
        elo = stats.EloBook().feed(games)
        self.assertEqual(elo.at(1, "2026-01-01T10:00:00Z"), stats.ELO_BASE)       # strictly before
        self.assertGreater(elo.at(1, "2026-01-01T10:30:00Z"), stats.ELO_BASE)
        self.assertGreater(elo.at(1), elo.at(1, "2026-01-01T10:30:00Z"))
        self.assertEqual(elo.games_before(1, "2026-01-01T11:00:00Z"), 1)
        self.assertAlmostEqual(stats.p_game(1600, 1500, 1.0), 1 / (1 + 10 ** (-0.25)), places=9)
        self.assertLess(stats.p_game(1600, 1500, 0.8), stats.p_game(1600, 1500, 1.0))
        self.assertAlmostEqual(stats.p_game(1500, 1500, 0.8), 0.5, places=12)

    def test_series_strength_nodes(self):
        for p, s in ((0.5, 0.9), (0.7, 0.9), (0.62, 0.3)):
            nodes = stats.logitnormal_nodes(p, s)
            self.assertAlmostEqual(sum(w for _, w in nodes), 1.0, places=9)
            self.assertAlmostEqual(sum(q * w for q, w in nodes), p, places=7)       # the marginal is kept
            self.assertGreater(stats.sweep_prob(p, s), p * p + (1 - p) ** 2)        # sweeps are more common
        self.assertEqual(stats.logitnormal_nodes(0.6, 0.0), [(0.6, 1.0)])
        rnd = random.Random(3)
        indep, corr = [], []
        for _ in range(3000):
            p = rnd.uniform(0.35, 0.75)
            indep.append((p, (rnd.random() < p) == (rnd.random() < p)))
            z = 1 / (1 + math.exp(-(math.log(p / (1 - p)) + 1.2 * rnd.gauss(0, 1))))
            corr.append((p, (rnd.random() < z) == (rnd.random() < z)))
        self.assertLess(stats.fit_sweep_sigma(indep), 0.4)
        self.assertGreater(stats.fit_sweep_sigma(corr), 0.6)
        self.assertEqual(stats.fit_sweep_sigma(corr[:10]), 0.0)                   # too few series

    def test_duration_fit_recovers_terms(self):
        rnd = random.Random(7)
        ratings = {t: 1500 + 40 * t for t in range(1, 11)}
        elo = FakeElo(ratings)
        a, b, c, e3 = 3.6, -0.2, 0.25, 0.08
        games = []
        t0 = _dt.datetime(2026, 5, 1, tzinfo=_dt.timezone.utc)
        for i in range(600):
            ta, tb = rnd.sample(range(1, 11), 2)
            rw = rnd.random() < 0.5
            xw = (ratings[ta] - ratings[tb]) / 400 if rw else (ratings[tb] - ratings[ta]) / 400
            me = ((ratings[ta] + ratings[tb]) / 2 - 1500) / 400
            dec = i % 5 == 0
            mins = math.exp(a + b * xw + c * me + (e3 if dec else 0.0))
            games.append({"id": i, "start": client.iso(int((t0 + _dt.timedelta(hours=i)).timestamp())),
                          "radiant_team_id": ta, "dire_team_id": tb, "radiant_win": 1 if rw else 0,
                          "duration": mins * 60, "tier": "professional",
                          "series_type": 1, "game_number": 3 if dec else 1})
        fit = stats.fit_duration(games, elo, "2026-01-01", "2027-01-01", min_games=50)
        self.assertAlmostEqual(fit["a"], a, places=3)
        self.assertAlmostEqual(fit["b"], b, places=3)
        self.assertAlmostEqual(fit["c"], c, places=3)
        self.assertAlmostEqual(fit["e3"], e3, places=3)
        sc = stats.duration_scenarios(fit, 0.0)
        self.assertAlmostEqual(sum(w for _, w in sc), 1.0, places=9)
        self.assertGreater(stats.duration_scenarios(fit, 0.0, decider=True)[3][0], sc[3][0])
        self.assertEqual(stats.fit_duration(games[:10], elo, "2026-01-01", "2027-01-01")["n"], 0)  # the default

    def test_dispersion_fit_recovers_frailty(self):
        rnd = random.Random(11)
        s2, d = 0.05, 1.4
        shape = 1.0 / s2
        resid = []
        for i in range(12000):
            u = rnd.gammavariate(shape, 1.0 / shape)
            for _g in (1, 2):
                mu = rnd.uniform(3, 9)
                lam = mu * u          # NB1 around lam: gamma-Poisson with shape lam / (d - 1), variance d * lam
                resid.append(((i,), _poisson(rnd, rnd.gammavariate(lam / (d - 1.0), d - 1.0)), mu))
        fit = stats.fit_dispersion(resid)
        self.assertAlmostEqual(fit["s2"], s2, delta=0.012)
        self.assertAlmostEqual(fit["d"], d, delta=0.08)
        self.assertAlmostEqual(fit["bias"], 1.0, delta=0.02)
        self.assertIsNone(stats.fit_dispersion(resid[:20])["s2"])

    def test_series_values_and_hits(self):
        rows = [{"series_id": 9, "game_number": 1, "kills": 5, "date": "2026-11-01T10:00:00Z", "opponent_id": 2},
                {"series_id": 9, "game_number": 2, "kills": 7, "date": "2026-11-01T11:00:00Z", "opponent_id": 2},
                {"series_id": 9, "game_number": 3, "kills": 4, "date": "2026-11-01T12:00:00Z", "opponent_id": 2},
                {"series_id": 8, "game_number": 1, "kills": 3, "date": "2026-10-01T10:00:00Z", "opponent_id": 3}]
        self.assertEqual([v["value"] for v in stats.series_values(rows, "kills_m12")], [12])
        self.assertEqual([v["value"] for v in stats.series_values(rows, "kills_m3")], [4])
        self.assertEqual([v["value"] for v in stats.baseline_values(rows, "kills_m3")], [5, 7, 4, 3])
        h = stats.hits(rows, "kills_m12", 11.5)
        self.assertEqual((h["n"], h["over"], h["rate"]), (1, 1, 1.0))


# ═════════════════════════════════════════════════════════════════════════════
PROF = {"stat": "kills", "pos": 1, "A_W": 9.0, "A_L": 4.5, "beta_W": 0.5, "beta_L": 1.6, "kappa_W": -0.3,
        "kappa_L": -0.5, "m_ref": stats.M_REF, "level": 1.1, "n": 120}
DUR = {"a": 3.66, "b": -0.18, "c": 0.25, "t": 0.25, "e3": 0.08,
       "resid_q": [-0.45, -0.24, -0.12, -0.03, 0.06, 0.14, 0.24, 0.46]}


def _mean(pmf):
    return sum(k * p for k, p in enumerate(pmf)) / sum(pmf)


def _var(pmf):
    m = _mean(pmf)
    return sum((k - m) ** 2 * p for k, p in enumerate(pmf)) / sum(pmf)


class Model(unittest.TestCase):
    def pm(self, **kw):
        base = dict(p_game=0.6, edge=0.15, duration=DUR, sigma_p=0.9, dispersion=1.5, frailty=0.03,
                    series_type=1, max_k=50, mean_rating=0.2, tempo=0.0)
        base.update(kw)
        return model.stat_pmfs(PROF, **base)

    def test_nb_matrix_is_core_odds(self):
        from core.odds import nb_pmf
        for mu, d in ((12.3, 1.35), (0.0, 1.4), (5.0, 1.0), (31.7, 2.1)):
            row = model._nb_matrix([mu], d, 60)[0]
            for k in (0, 1, 5, 12, 30, 60):
                self.assertAlmostEqual(row[k], nb_pmf(k, mu, d), places=12)

    def test_pmfs_sum_and_means(self):
        pm = self.pm()
        for k in ("game", "m12", "m3"):
            self.assertAlmostEqual(sum(pm[k]), 1.0, places=6)
        self.assertAlmostEqual(_mean(pm["m12"]), 2 * _mean(pm["game"]), places=4)
        self.assertGreater(_mean(pm["m3"]), 0)
        self.assertIsNone(self.pm(series_type=3)["m3"])                   # a BO2 has no map 3
        self.assertEqual(self.pm(series_type=3)["p_decider"], 0.0)

    def test_frailty_and_series_strength_widen_without_moving(self):
        base = self.pm(frailty=0.0, sigma_p=0.0)
        fr = self.pm(frailty=0.08, sigma_p=0.0)
        sg = self.pm(frailty=0.0, sigma_p=1.2)
        self.assertAlmostEqual(_mean(fr["m12"]), _mean(base["m12"]), places=3)
        self.assertAlmostEqual(_mean(sg["m12"]), _mean(base["m12"]), places=3)
        self.assertGreater(_var(fr["m12"]), _var(base["m12"]))
        self.assertGreater(_var(sg["m12"]), _var(base["m12"]))

    def test_map3_is_a_decider(self):
        fav = self.pm(p_game=0.8, sigma_p=0.9)
        self.assertLess(fav["p_win_decider"], 0.8)                        # 1-1 is evidence the teams are close
        self.assertAlmostEqual(fav["p_decider"],
                               sum(w * 2 * p * (1 - p) for p, w in stats.logitnormal_nodes(0.8, 0.9)), places=9)
        bo5 = self.pm(p_game=0.8, sigma_p=0.9, series_type=2)
        self.assertAlmostEqual(_mean(bo5["m3"]), _mean(bo5["game"]), places=6)   # always played, not a decider
        self.assertEqual(bo5["p_decider"], 1.0)

    def test_minutes_and_rating_level(self):
        long_ = model.stat_pmfs(PROF, p_game=0.5, edge=0.0, duration=dict(DUR, a=3.9), dispersion=1.4)
        short = model.stat_pmfs(PROF, p_game=0.5, edge=0.0, duration=dict(DUR, a=3.4), dispersion=1.4)
        self.assertGreater(_mean(long_["m12"]), _mean(short["m12"]))
        hi = model.stat_pmfs(PROF, p_game=0.5, edge=0.0, duration=DUR, dispersion=1.4, mean_rating=0.6)
        lo = model.stat_pmfs(PROF, p_game=0.5, edge=0.0, duration=DUR, dispersion=1.4, mean_rating=0.0)
        self.assertLess(_mean(hi["game"]), _mean(lo["game"]) * 1.2)        # kappa < 0 offsets longer games

    def test_price_lean_agrees_with_fair_line(self):
        rnd = random.Random(5)
        for _ in range(200):
            pm = self.pm(p_game=rnd.uniform(0.2, 0.8), edge=rnd.uniform(-0.3, 0.3))["m12"]
            line = rnd.choice([x + 0.5 for x in range(5, 30)] + [15.0, 20.0])
            pr = model.price(pm, "kills_m12", line, calib={})
            self.assertEqual(pr["lean"] == "OVER", pr["projection"] > line or
                             (pr["projection"] == line and pr["p_over_settled"] >= 0.5))
            self.assertEqual(pr["lean"] == "OVER", pr["p_over_settled"] >= 0.5)
            self.assertAlmostEqual(pr["p_over"] + pr["p_under"] + pr["p_push"], 1.0, places=3)
            if not float(line).is_integer():
                self.assertEqual(pr["p_push"], 0.0)

    def test_project_interface_and_errors(self):
        pr = model.project(PROF, "kills_m12", 17.5, p_game=0.6, edge=0.1, duration=DUR, sigma_p=0.9)
        for k in ("projection", "mean", "p_over_settled", "lean", "confidence", "inputs", "model_version"):
            self.assertIn(k, pr)
        self.assertEqual(pr["model_version"], model.MODEL_VERSION)
        self.assertIn("p_decider", pr["inputs"])
        with self.assertRaises(ValueError):
            model.project(PROF, "hs_m1", 3.5, p_game=0.6, edge=0.1, duration=DUR)
        with self.assertRaises(ValueError):
            model.project(PROF, "kills_m3", 4.5, p_game=0.6, edge=0.1, duration=DUR, series_type=3)
        self.assertEqual(model.calibrated(0.62, {}), 0.62)
        self.assertAlmostEqual(model.calibrated(0.62, {"a": 0.0, "b": 1.0}), 0.62, places=9)
        self.assertLess(model.calibrated(0.7, {"a": 0.0, "b": 0.5}), 0.7)


# ═════════════════════════════════════════════════════════════════════════════
NOW = _dt.datetime(2026, 11, 24, 12, 0, tzinfo=_dt.timezone.utc)


def synthetic_league(seed: int = 1, days: int = 80):
    """Four teams of five, one best-of-three a day, rows built through the
    store's own derivation (store.player_game_rows, store.series_state)."""
    rnd = random.Random(seed)
    teams = {101: {"id": 101, "name": "Alpha Esports", "tag": "ALP"}, 102: {"id": 102, "name": "Bravo", "tag": "BRV"},
             103: {"id": 103, "name": "Charlie Gaming", "tag": "CHA"}, 104: {"id": 104, "name": "Delta", "tag": "DLT"}}
    strength = {101: 0.68, 102: 0.55, 103: 0.45, 104: 0.32}
    roster = {t: [t * 10 + i for i in range(1, 6)] for t in teams}
    players = [{"id": a, "name": f"P{a}", "team_id": t, "team_name": teams[t]["name"], "team_tag": teams[t]["tag"],
                "is_pro": 1} for t, accs in roster.items() for a in accs]
    players.append({"id": 9999, "name": "P1011", "team_id": 777, "team_name": "Copycat", "is_pro": 0})  # never played
    games, pg, series = [], [], []
    gid, sid = 1, 500
    t0 = int((NOW - _dt.timedelta(days=days)).timestamp())
    for day in range(days):
        a, b = rnd.sample(sorted(teams), 2)
        wins, sgames, gn = {a: 0, b: 0}, [], 0
        while max(wins.values()) < 2:
            gn += 1
            a_won = rnd.random() < strength[a] / (strength[a] + strength[b])
            rad, dire = (a, b) if gn % 2 else (b, a)
            rw = a_won if rad == a else not a_won
            wins[a if a_won else b] += 1
            dur = int(rnd.uniform(26, 52) * 60)
            st = t0 + day * 86400 + (gn - 1) * 3900
            g = {"id": gid, "series_id": sid, "series_type": 1, "game_number": gn, "start_time": st,
                 "start": client.iso(st), "duration": dur, "radiant_win": 1 if rw else 0,
                 "radiant_team_id": rad, "dire_team_id": dire, "leagueid": 1, "tier": "professional"}
            raw = []
            for side, team in ((1, rad), (0, dire)):
                won = bool(rw) == bool(side)
                for i, acc in enumerate(roster[team]):
                    f = dur / 2400.0
                    raw.append({"account_id": acc, "player_slot": (0 if side else 128) + i, "is_radiant": side,
                                "kills": _poisson(rnd, [8, 8, 5, 3, 2][i] * (1.5 if won else 0.75) * f),
                                "deaths": _poisson(rnd, [2, 3, 4, 5, 6][i] * (0.6 if won else 1.4) * f),
                                "assists": _poisson(rnd, [8, 10, 12, 15, 15][i] * (1.5 if won else 0.75) * f),
                                "gpm": [720, 640, 540, 340, 300][i] + rnd.randint(-25, 25),
                                "net_worth": 20000 - 3000 * i, "last_hits": 400 - 70 * i,
                                "lane_role": [1, 2, 3, 3, 1][i]})
            g["radiant_score"] = sum(r["kills"] for r in raw if r["is_radiant"])
            g["dire_score"] = sum(r["kills"] for r in raw if not r["is_radiant"])
            pg.extend(store.player_game_rows(g, raw))
            games.append(g)
            sgames.append(g)
            gid += 1
        stt = store.series_state(sgames)
        stt.pop("numbers")
        series.append({"id": sid, **stt})
        sid += 1
    leagues = {1: {"id": 1, "name": "Synthetic League", "tier": "professional", "junk": 0}}
    return pg, games, series, leagues, teams, players


class Interface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = service.build_context(*synthetic_league(), now=NOW)

    def test_project_interface(self):
        p = service.project_ctx(self.ctx, "P1011", "kills_m12", 15.5, opponent="Delta")
        for k in ("sport", "player", "player_id", "team", "opponent", "market", "line", "projection",
                  "projection_mean", "p_over", "p_under", "p_push", "lean", "edge", "confidence",
                  "model_version", "drivers", "games"):
            self.assertIn(k, p)
        self.assertEqual((p["sport"], p["player_id"], p["team"], p["opponent"]), ("dota2", 1011, "Alpha Esports", "Delta"))
        self.assertEqual(p["lean"] == "OVER", p["projection"] > 15.5)
        self.assertTrue(p["drivers"]["opponent_matched"])
        self.assertEqual(p["drivers"]["position"], 1)
        self.assertLessEqual(len(p["games"]), 20)
        self.assertTrue(all(g["value"] >= 0 for g in p["games"]))
        sup = service.project_ctx(self.ctx, "P1015", "kills_m12", 15.5, opponent="Delta")
        self.assertLess(sup["projection"], p["projection"])                 # a position 5 kills less
        weak = service.project_ctx(self.ctx, "P1041", "kills_m12", 15.5, opponent="Alpha")
        strong = service.project_ctx(self.ctx, "P1011", "kills_m12", 15.5, opponent="Delta")
        self.assertGreater(strong["drivers"]["p_game"], 0.5)
        self.assertLess(weak["drivers"]["p_game"], 0.5)
        no_line = service.project_ctx(self.ctx, "P1011", "kills_m12", None, opponent="Delta")
        self.assertNotIn("lean", no_line)
        self.assertIsNone(no_line["line"])

    def test_cannot_price(self):
        self.assertEqual(service.project_ctx(self.ctx, "Nobody", "kills_m12", 15.5), {})
        self.assertEqual(service.project_ctx(self.ctx, "P1011", "fantasy_m12", 40.5), {})
        self.assertEqual(service.project_ctx(self.ctx, "P1011", "kills_m3", 5.5, series_type=3), {})
        self.assertEqual(service.project_ctx(None, "P1011", "kills_m12", 15.5), {})
        unmatched = service.project_ctx(self.ctx, "P1011", "kills_m12", 15.5, opponent="Nobody FC")
        self.assertFalse(unmatched["drivers"]["opponent_matched"])          # an average tier 1-2 side
        later = dict(self.ctx, now=client.iso(int((NOW + _dt.timedelta(days=90)).timestamp())))
        self.assertEqual(service.project_ctx(later, "P1011", "kills_m12", 15.5), {})      # stale player

    def test_map3_and_deaths(self):
        m3 = service.project_ctx(self.ctx, "P1011", "kills_m3", 5.5, opponent="Bravo")
        self.assertTrue(m3 and 0 < m3["drivers"]["p_decider"] < 1)
        bo5 = service.project_ctx(self.ctx, "P1011", "kills_m3", 5.5, opponent="Bravo", series_type=2)
        self.assertEqual(bo5["drivers"]["p_decider"], 1.0)
        d_strong = service.project_ctx(self.ctx, "P1015", "deaths_m12", 8.5, opponent="Delta")
        d_weak = service.project_ctx(self.ctx, "P1045", "deaths_m12", 8.5, opponent="Alpha")
        self.assertGreater(d_weak["projection_mean"], d_strong["projection_mean"])

    def test_board_search_log_display(self):
        with mock.patch.object(service, "context", lambda force=False: self.ctx):
            board = service.price_board([{"player": "P1011", "player_key": "p1011", "market": "kills_m12",
                                          "line": 15.5, "opponent": "Delta"},
                                         {"player": "Nobody", "player_key": "nobody", "market": "kills_m12",
                                          "line": 15.5},
                                         {"player": "P1011", "player_key": "p1011", "market": "hs_m1", "line": 3.5}])
            self.assertEqual(set(board), {("p1011", "kills_m12")})
            ours = board[("p1011", "kills_m12")]
            for k in ("projection", "line", "lean", "confidence", "edge", "p_over", "model_version", "prop"):
                self.assertIn(k, ours)
            self.assertEqual(service.search("p101")[0]["name"][:4], "P101")
            log_ = service.player_log("P1011")
            self.assertTrue(log_ and {"date", "opponent", "kills", "assists", "deaths", "kills_map3"} <= set(log_[0]))
            p = service.project("P1011", "kills_m12", 15.5, opponent="Delta")
            shown = service.display_drivers("kills_m12", p["drivers"])
            self.assertEqual(shown["Position"], "1 (carry)")
            self.assertIn("Kills per game on a win", shown)
            self.assertIn("Team win chance per game", shown)
            m3 = service.display_drivers("kills_m3", service.project("P1011", "kills_m3", 5.5)["drivers"])
            self.assertNotIn("Chance of a map 3", m3)
        with mock.patch.object(service, "context", mock.MagicMock(side_effect=RuntimeError("down"))):
            self.assertEqual(service.project("P1011", "kills_m12", 15.5), {})
            self.assertEqual(service.price_board([{"player": "P1011", "market": "kills_m12", "line": 15.5}]), {})
            self.assertEqual(service.search("p"), [])
            self.assertEqual(service.player_log("P1011"), [])

    def test_ready(self):
        with mock.patch.dict(service._ready_memo, {"at": 0.0, "ok": False}):
            with mock.patch.object(store, "ready", lambda: True), \
                    mock.patch.object(store, "stamp", lambda: (10, client.iso(int(_dt.datetime.now(_dt.timezone.utc).timestamp())))):
                self.assertTrue(service.ready())
        with mock.patch.dict(service._ready_memo, {"at": 0.0, "ok": True}):
            with mock.patch.object(store, "ready", lambda: True), \
                    mock.patch.object(store, "stamp", lambda: (10, "2026-01-01T00:00:00Z")):
                self.assertFalse(service.ready())
        self.assertEqual(service.SPORT, "dota2")
        self.assertTrue(set(service.LIVE_MARKETS) <= set(service.MARKETS))


# ═════════════════════════════════════════════════════════════════════════════
class ShadowRecord(unittest.TestCase):
    """The live record (run_shadow / grade_pending): every book line priced by
    the Board's path and logged under the model version; graded from the
    store once the series is in it; Map 3 VOID after a 2-0; a series not yet
    stored, or a map 3 whose series is still open, stays PENDING."""

    @classmethod
    def setUpClass(cls):
        cls.data = synthetic_league()
        cls.ctx = service.build_context(*cls.data, now=NOW)

    def setUp(self):
        pg, games, series, leagues, teams, players = self.data
        self.assertIsNotNone(store.init("sqlite://"))
        for cls_ in store.TABLES.values():
            with store._Session() as s:
                s.query(cls_).delete()
                s.commit()
        store.upsert("games", games)
        store.upsert("player_games", pg)
        store.upsert("series", series)
        store.upsert("leagues", list(leagues.values()))
        store.upsert("teams", list(teams.values()))
        store.upsert("players", players)
        service._ctx.update(at=1e18, data=self.ctx)                 # the cached context, never rebuilt here
        self.addCleanup(lambda: service._ctx.update(at=0.0, data=None))
        alpha = [s for s in series if 101 in (s["team1_id"], s["team2_id"]) and s["complete"]]
        self.sweep = max((s for s in alpha if s["games"] == 2), key=lambda s: s["start"])
        self.decider = max((s for s in alpha if s["games"] == 3), key=lambda s: s["start"])

    def offer(self, market, line, s, player="P1011"):
        return {"book": "underdog", "sport": "dota2", "market": market, "player": player,
                "player_key": player.lower(), "line": line, "team": "Alpha Esports", "opponent": "Bravo",
                "start": s["start"]}

    def _now(self, when=None):
        fixed = when or NOW

        class _D(_dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed
        return mock.patch.object(service._dt, "datetime", _D)

    def test_log_then_grade(self):
        offers = [self.offer("kills_m12", 15.5, self.decider), self.offer("kills_m3", 5.5, self.decider),
                  self.offer("kills_m3", 5.5, self.sweep), self.offer("assists_m12", 20.5, self.sweep),
                  self.offer("kills_m12", 15.5, self.sweep, player="Nobody")]
        with mock.patch.object(lines, "fetch_lines", return_value=(offers, {"underdog": {"dota2_kept": 5}})):
            rep = service.run_shadow()
        self.assertEqual((rep["offers"], rep["projected"], rep["unpriced"], rep["logged"]), (5, 4, 1, 4))
        rows = store.shadow_rows()
        self.assertTrue(all(r["sport"] == "dota2" and r["result"] == "PENDING" and r["player_id"] == 1011
                            and r["model_version"] == model.MODEL_VERSION for r in rows))
        self.assertTrue(all(json.loads(r["inputs"]).get("projection") is not None for r in rows))
        with mock.patch.object(lines, "fetch_lines", return_value=(offers, {})):
            self.assertEqual(service.run_shadow()["logged"], 0)               # the same lines are not re-logged
        with self._now():
            g = service.grade_pending(days_back=120)
        self.assertEqual((g["checked"], g["graded"], g["void"]), (4, 3, 1))
        by = {(r["market"], r["series_id"]): r for r in store.shadow_rows()}
        own = {(r["series_id"], r["game_number"]): r for r in self.data[0] if r["account_id"] == 1011}
        m12 = by[("kills_m12", self.decider["id"])]
        self.assertEqual(m12["actual"], own[(self.decider["id"], 1)]["kills"] + own[(self.decider["id"], 2)]["kills"])
        self.assertEqual(m12["result"], "PUSH" if m12["actual"] == 15.5 else
                         ("W" if (m12["actual"] > 15.5) == (m12["lean"] == "OVER") else "L"))
        self.assertEqual(by[("kills_m3", self.decider["id"])]["actual"], own[(self.decider["id"], 3)]["kills"])
        self.assertEqual(by[("kills_m3", self.sweep["id"])]["result"], "VOID")
        a12 = by[("assists_m12", self.sweep["id"])]
        self.assertEqual(a12["actual"], own[(self.sweep["id"], 1)]["assists"] + own[(self.sweep["id"], 2)]["assists"])

    def test_pending_until_the_series_is_known(self):
        # a listed start 6 h after a series began and 18 h before the next one:
        # outside the -3 h / +12 h window of both, so nothing to settle on
        later = dict(self.decider, start=client.iso(int(_dt.datetime.fromisoformat(
            self.decider["start"].replace("Z", "+00:00")).timestamp()) + 6 * 3600))
        with mock.patch.object(lines, "fetch_lines", return_value=([self.offer("kills_m12", 15.5, later)], {})):
            self.assertEqual(service.run_shadow()["logged"], 1)
        # an open BO3 (1-1, game 3 not stored yet): map 3 waits
        open_s = dict(self.decider)
        with store._Session() as s:
            o = s.get(store.TABLES["series"], int(open_s["id"]))
            o.complete, o.games = 0, 2
            s.commit()
        third = [r for r in self.data[0] if r["series_id"] == open_s["id"] and r["game_number"] == 3]
        with store._Session() as s:
            for r in third:
                s.delete(s.get(store.TABLES["player_games"], (r["match_id"], r["account_id"])))
            s.commit()
        with mock.patch.object(lines, "fetch_lines", return_value=([self.offer("kills_m3", 5.5, open_s)], {})):
            self.assertEqual(service.run_shadow()["logged"], 1)
        with self._now():
            g = service.grade_pending(days_back=120)
        self.assertEqual((g["graded"], g["void"], g["unmatched"], g["waiting"]), (0, 0, 1, 1))
        self.assertTrue(all(r["result"] == "PENDING" for r in store.shadow_rows()))
        with self._now(NOW + _dt.timedelta(days=60)):
            self.assertEqual(service.grade_pending(days_back=10)["checked"], 0)    # too old to chase

    def test_pick_series_and_never_raises(self):
        games = [{"series_id": 7, "game_number": 1, "date": "2026-11-20T15:10:00Z"},
                 {"series_id": 7, "game_number": 2, "date": "2026-11-20T16:00:00Z"},
                 {"series_id": 8, "game_number": 1, "date": "2026-11-20T21:00:00Z"}]
        self.assertEqual(service.pick_series(games, "2026-11-20", "2026-11-20T15:00:00Z")[0], 7)
        self.assertEqual(service.pick_series(games, "2026-11-20", "2026-11-20T20:30:00Z")[0], 8)
        self.assertEqual(service.pick_series(games, "2026-11-20", "2026-11-22T20:30:00Z"), (None, None))
        self.assertEqual(service.pick_series(games, "2026-11-20", None)[0], 7)          # the slate's earliest
        self.assertEqual(service.pick_series([], "2026-11-20", None), (None, None))
        with mock.patch.object(store, "shadow_rows", mock.MagicMock(side_effect=RuntimeError("db down"))):
            self.assertIn("error", service.grade_pending())
        with mock.patch.object(lines, "fetch_lines", mock.MagicMock(side_effect=RuntimeError("books down"))):
            self.assertIn("error", service.run_shadow())


class LevelCorrection(unittest.TestCase):
    """stats.level_multipliers: the league's recent output over the model's
    mean, from residuals that settled inside the window only."""

    def test_window_alpha_and_minimum(self):
        at = "2026-10-15T00:00:00Z"
        resid = {"kills": [], "assists": [], "deaths": []}
        for i in range(40):
            day = _dt.datetime(2026, 9, 1, tzinfo=_dt.timezone.utc) + _dt.timedelta(days=i, hours=12)
            iso = day.strftime("%Y-%m-%dT%H:%M:%SZ")
            ratio = 1.10 if day >= _dt.datetime(2026, 9, 17, tzinfo=_dt.timezone.utc) else 0.5   # older: outside
            for s in resid:
                for _ in range(40):
                    resid[s].append(((i, 0), 10.0 * ratio, 10.0, iso))
        m = stats.level_multipliers(resid, at, 28, {"kills": 0.0, "assists": 0.5, "deaths": 1.0})
        self.assertEqual(m["kills"], 1.0)
        self.assertAlmostEqual(m["assists"], 1.10 ** 0.5, places=9)
        self.assertAlmostEqual(m["deaths"], 1.10, places=9)
        self.assertEqual(stats.level_multipliers(resid, at, None, {"assists": 0.5})["assists"], 1.0)
        self.assertEqual(stats.level_multipliers(resid, at, 28, {"assists": 0.5}, min_games=10 ** 6)["assists"], 1.0)
        # what settled after the cut never counts
        late = dict(resid, assists=resid["assists"] + [((99, 0), 1000.0, 10.0, "2026-10-14T23:00:00Z")] * 50)
        self.assertAlmostEqual(stats.level_multipliers(late, at, 28, {"assists": 0.5})["assists"], 1.10 ** 0.5,
                               places=9)
        self.assertIsNone(backtest.DEFAULT_OPTS["level_window"])               # off in v1


# ═════════════════════════════════════════════════════════════════════════════
class BacktestHelpers(unittest.TestCase):
    def test_proxy_lines(self):
        self.assertEqual(backtest.half(10.0), 10.5)
        self.assertEqual(backtest.half(10.99), 10.5)
        self.assertEqual(backtest.proxy_line(10.2, 14.0, "l10"), 10.5)
        self.assertEqual(backtest.proxy_line(10.2, 14.0, "blend"), 12.5)
        self.assertEqual(backtest.proxy_line(10.2, 14.0, "szn"), 14.5)

    def _rows(self, n, start="2026-06-01", seed=2):
        """An over-confident model: stated P(lean) p, real hit chance 0.5 + (p - 0.5) / 2."""
        rnd = random.Random(seed)
        d0 = _dt.date.fromisoformat(start)
        out = []
        for i in range(n):
            d = d0 + _dt.timedelta(days=i % 70)
            p = rnd.uniform(0.52, 0.9)
            hit = rnd.random() < 0.5 + (p - 0.5) / 2
            out.append({"start": d.isoformat() + "T12:00:00Z", "market": "kills_m12", "rule": "l10", "line": 10.5,
                        "lean": "OVER", "p_lean": p, "p_over": p, "actual": 12 if hit else 9, "proj": 11.0,
                        "mean": 11.2, "l10avg": 10.8, "szn": 10.9, "l10_over": 6, "l10_under": 4, "l10_n": 10})
        return out

    def test_calibration_walk_uses_only_earlier_weeks(self):
        rows = self._rows(3000)
        cal = backtest.calibrate_walk(rows, 28)
        first_week = min(r["start"] for r in rows)[:10]
        wk0 = [r for r in cal if r["start"][:10] == first_week]
        self.assertTrue(all(r["p_lean"] == r["p_lean_raw"] for r in wk0))      # nothing before: uncalibrated
        late = [r for r in cal if r.get("cal_b") is not None]
        self.assertTrue(late)
        self.assertTrue(all(r["cal_b"] < 1.0 for r in late))                    # the over-confidence is seen
        stated = sum(r["p_lean"] for r in late) / len(late)
        real = sum(1 for r in late if r["actual"] > r["line"]) / len(late)
        self.assertAlmostEqual(stated, real, delta=0.03)
        raw = sum(r["p_lean_raw"] for r in late) / len(late)
        self.assertGreater(raw - real, 0.05)

    def test_summarize_criteria(self):
        rows = self._rows(800)
        s = backtest.summarize(rows)
        self.assertEqual(s["n"], 800)
        self.assertEqual(set(s["criteria"]), {"mae", "hit", "slope", "brier"})
        self.assertEqual(s["pass"], all(s["criteria"].values()))
        self.assertAlmostEqual(s["hit"], s["hit_same"], places=9)              # the L10 leans on every row
        self.assertEqual(backtest.summarize([]), {"n": 0})


class WideIds(unittest.TestCase):
    """11/24: OpenDota match ids (~8.6e9) overflowed Postgres int4 and every
    production game insert failed; the id columns are BIGINT."""

    def test_ids_are_bigint(self):
        from sqlalchemy import BigInteger
        from esports.dota2 import store as ds
        for table, col in ds._WIDE:
            cls = next(c for c in ds.TABLES.values() if c.__tablename__ == table)
            self.assertIsInstance(cls.__table__.c[col].type, BigInteger, (table, col))
