"""
Book adapters (FREEZE_LOG 104) on trimmed real payloads saved 2026-11-23.

Every test runs offline: each adapter's `get_json` is replaced by a router
over tests/fixtures/books/<book>/, and the adapter's `time` module by a
clock frozen at 2026-11-23 21:00 UTC (before every fixture event).

Run (the backend's tests are unittest; pytest also collects them):
    cd backend; py -3 -m unittest tests.test_books_adapters -v
"""
import copy
import json
import os
import time as _time
import unittest
from unittest import mock

from src import books
from src.books import (betrivers, bovada, draftkings, fanduel, kalshi, pinnacle, prizepicks,
                       sleeper, underdog)
from src.books.http import Blocked, Unavailable
from src.books.schema import KINDS, MARKETS, SPORTS, Offer, american_from_decimal, american_from_prob

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "books")
NOW = 1795467600.0          # 2026-11-23T21:00:00Z


def fx(*parts):
    with open(os.path.join(FIX, *parts), encoding="utf-8") as fh:
        return json.load(fh)


class _Clock:
    """Stands in for the `time` module inside an adapter."""
    time = staticmethod(lambda: NOW)
    strftime = staticmethod(_time.strftime)
    gmtime = staticmethod(_time.gmtime)


def _router(routes, calls=None):
    """get_json stand-in: the first (predicate, payload) whose predicate
    accepts (url, params) answers. An unexpected URL fails the test."""
    def fake(url, headers=None, params=None, timeout=25.0, min_interval=0.35, impersonate=None):
        if calls is not None:
            calls.append({"url": url, "params": dict(params or {}), "impersonate": impersonate,
                          "min_interval": min_interval})
        for pred, payload in routes:
            if pred(url, params or {}):
                return copy.deepcopy(payload)
        raise AssertionError(f"unexpected request {url} {params}")
    return fake


def _contains(s):
    return lambda url, params: s in url


def _ends(s):
    return lambda url, params: url.endswith(s)


def two_way(offers):
    return [o for o in offers if o.over is not None and o.under is not None]


class AdapterCase(unittest.TestCase):
    def setUp(self):
        # the four books that share a payload between fetch() and fetch_games()
        # keep it in a module cache; every test starts with it empty
        for mod in (pinnacle, draftkings, betrivers, bovada):
            self.patch(mod, "_shared", {})

    def patch(self, target, name, value):
        p = mock.patch.object(target, name, value)
        p.start()
        self.addCleanup(p.stop)

    def freeze(self, mod):
        self.patch(mod, "time", _Clock)

    def check(self, offers, sport, min_n=1):
        """What every adapter promises about its rows."""
        self.assertGreaterEqual(len(offers), min_n)
        for o in offers:
            self.assertIsInstance(o, Offer)
            self.assertTrue(o.ok(), o)
            self.assertEqual(o.sport, sport)
            self.assertIn(o.sport, SPORTS)
            self.assertIn(o.market, MARKETS)
            self.assertIn(o.kind, KINDS)
            self.assertTrue(o.player and o.player_key)
            self.assertIsInstance(o.line, float)
            for side in (o.over, o.under):
                self.assertTrue(side is None or (isinstance(side, int) and not isinstance(side, bool)), side)
            if o.kind in ("standard", "goblin", "demon"):
                self.assertIsNone(o.over)
                self.assertIsNone(o.under)
            if o.kind == "ladder":
                self.assertIsNone(o.under)
                self.assertIsNotNone(o.over)
            if o.start is not None:
                self.assertTrue(len(o.start) == 20 and o.start.endswith("Z"), o.start)
        return offers


class Registry(AdapterCase):
    def test_every_adapter_declares_the_contract(self):
        for name in books.ADAPTERS:
            with self.subTest(name=name):
                mod = books.adapter(name)
                self.assertIsNotNone(mod, f"{name} failed to import")
                self.assertEqual(mod.NAME, name)
                self.assertTrue(isinstance(mod.LABEL, str) and mod.LABEL)
                self.assertIn(mod.KIND, ("sportsbook", "dfs", "exchange"))
                if getattr(books, "KINDS", None):
                    self.assertEqual(mod.KIND, books.KINDS.get(name))
                self.assertTrue(mod.SPORTS and set(mod.SPORTS) <= set(SPORTS))
                self.assertTrue(callable(mod.fetch))


class Pinnacle(AdapterCase):
    def test_nba(self):
        self.freeze(pinnacle)
        calls = []
        self.patch(pinnacle, "get_json", _router([
            (_contains("/leagues/487/matchups"), fx("pinnacle", "matchups_nba.json")),
            (_contains("/leagues/487/markets/straight"), fx("pinnacle", "straight_nba.json")),
        ], calls))
        offers = self.check(pinnacle.fetch("nba"), "nba", 4)
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(c["impersonate"] is None for c in calls))      # plain requests
        self.assertEqual({o.market for o in offers}, {"points", "threes", "pts_reb_ast", "assists"})
        self.assertEqual(len(two_way(offers)), len(offers))
        hart = next(o for o in offers if o.player == "Isaiah Hartenstein")
        self.assertEqual((hart.market, hart.line, hart.over, hart.under, hart.kind),
                         ("points", 8.5, -128, -103, "main"))
        self.assertEqual((hart.home, hart.away, hart.start),
                         ("Indiana Pacers", "Oklahoma City Thunder", "2026-11-24T00:40:00Z"))
        self.assertFalse(any("Total" in o.player for o in offers))
        self.assertTrue(any(o.player == "Michael Porter Jr." and o.player_key == "michael porter"
                            for o in offers))

    def test_nhl_units_are_hockey_markets(self):
        offers = self.check(pinnacle.parse("nhl", fx("pinnacle", "matchups_nhl.json"),
                                           fx("pinnacle", "straight_nhl.json"), now=NOW), "nhl", 2)
        self.assertEqual({o.market for o in offers}, {"goals", "shots"})

    def test_nfl_touchdowns_only_at_half_a_point(self):
        offers = self.check(pinnacle.parse("nfl", fx("pinnacle", "matchups_nfl.json"),
                                           fx("pinnacle", "straight_nfl.json"), now=NOW), "nfl", 2)
        td = [o for o in offers if o.market == "anytime_td"]
        self.assertTrue(td and all(o.line == 0.5 for o in td))
        self.assertFalse(any("Field Goals" in (o.book_market or "") for o in offers))   # unmapped

    def test_skips_started_events(self):
        late = NOW + 30 * 86400
        self.assertEqual(pinnacle.parse("nba", fx("pinnacle", "matchups_nba.json"),
                                        fx("pinnacle", "straight_nba.json"), now=late), [])

    def test_blocked_propagates(self):
        def refuse(*a, **k):
            raise Blocked("guest.api.arcadia.pinnacle.com: cloudflare challenge (HTTP 403)")
        self.patch(pinnacle, "get_json", refuse)
        with self.assertRaises(Blocked):
            pinnacle.fetch("nba")


class DraftKings(AdapterCase):
    def test_nba(self):
        self.freeze(draftkings)
        calls = []
        self.patch(draftkings, "get_json", _router([
            (_contains("/categories/1215/subcategories/12488"), fx("draftkings", "sub_nba_points.json")),
            (_contains("/categories/583/subcategories/5001"), fx("draftkings", "sub_nba_pra.json")),
            (_ends("/leagues/42648"), fx("draftkings", "league_nba.json")),
        ], calls))
        offers = self.check(draftkings.fetch("nba"), "nba", 4)
        # the catalogue + exactly the two mapped subcategories (the "Points" ladders are not read)
        self.assertEqual(len(calls), 3)
        self.assertTrue(all(c["impersonate"] is True for c in calls))      # the house client
        self.assertEqual({o.market for o in offers}, {"points", "pts_reb_ast"})
        self.assertEqual(len(two_way(offers)), len(offers))
        self.assertTrue(all(o.kind == "main" for o in offers))
        ty = next(o for o in offers if o.player == "Ty Jerome" and o.market == "points")
        self.assertEqual((ty.line, ty.over, ty.under), (22.5, -120, -106))
        self.assertEqual((ty.team, ty.opponent, ty.home, ty.away), ("MEM", "CHA", "CHA Hornets", "MEM Grizzlies"))

    def test_anytime_td_is_a_one_sided_rung(self):
        offers = self.check(draftkings.parse_sub("nfl", "anytime_td", fx("draftkings", "sub_nfl_td.json"),
                                                 now=NOW), "nfl", 2)
        self.assertTrue(all(o.kind == "ladder" and o.line == 0.5 and o.under is None for o in offers))
        self.assertTrue(all(o.book_market == "Anytime TD Scorer" for o in offers))   # not 1st TD / 2+
        self.assertFalse(any("No Touchdown" in o.player for o in offers))
        self.assertTrue(any(o.player == "Ja'Marr Chase" and o.over == -160 and o.team == "CIN" for o in offers))


class FanDuel(AdapterCase):
    def test_converts_module_rows(self):
        from src import fanduel_props
        rows = fx("fanduel", "rows_nba.json")
        self.patch(fanduel_props, "props", lambda sport, date=None, alt=False: copy.deepcopy(rows))
        offers = self.check(fanduel.fetch("nba"), "nba", 3)
        self.assertEqual(len(offers), 3)                                   # the "dunks" row is dropped
        main = [o for o in offers if o.kind == "main"]
        self.assertTrue(main and all(o.market == "points" and o.over is not None and o.under is not None
                                     for o in main))
        rung = next(o for o in offers if o.kind == "ladder")
        self.assertEqual(rung.market, "rebounds")
        self.assertIsNone(rung.under)
        simons = next(o for o in main if o.player == "Anfernee Simons")
        self.assertEqual((simons.line, simons.over, simons.under), (8.5, -128, 100))
        self.assertEqual((simons.home, simons.away, simons.start),
                         ("Philadelphia 76ers", "Portland Trail Blazers", "2026-11-24T00:10:00Z"))
        self.assertEqual(fanduel.fetch("nhl"), [])


class BetRivers(AdapterCase):
    def test_nba(self):
        self.freeze(betrivers)
        calls = []
        self.patch(betrivers, "get_json", _router([
            (_contains("/listView/basketball/nba/"), fx("betrivers", "list_nba.json")),
            (_contains("/betoffer/event/"), fx("betrivers", "event_nba.json")),
        ], calls))
        offers = self.check(betrivers.fetch("nba"), "nba", 4)
        self.assertEqual(len(calls), 2)                                    # the STARTED event is skipped
        self.assertEqual(calls[1]["params"].get("includeParticipants"), "true")
        pts = next(o for o in offers if o.market == "points" and o.kind == "main")
        self.assertEqual((pts.player, pts.line, pts.over, pts.under), ("Donovan Clingan", 11.5, -105, -129))
        self.assertEqual((pts.team, pts.opponent), ("POR Trail Blazers", "PHI 76ers"))
        rung = next(o for o in offers if o.market == "points" and o.kind == "ladder")
        self.assertEqual((rung.player, rung.line, rung.over), ("Damian Lillard", 17.5, -250))   # "18+"
        dd = next(o for o in offers if o.market == "double_double")
        self.assertEqual((dd.kind, dd.line), ("ladder", 0.5))
        self.assertTrue(any(o.market == "first_q_points" for o in offers))
        self.assertFalse(any("First Half" in (o.book_market or "") or o.book_market == "Moneyline"
                             for o in offers))

    def test_nhl_yes_no_rungs_and_one_main(self):
        payload = fx("betrivers", "event_nhl.json")
        offers = self.check(betrivers.parse_event("nhl", copy.deepcopy(payload), now=NOW), "nhl", 4)
        by = {o.market: o for o in offers}
        self.assertEqual(by["hockey_assists"].kind, "main")               # a priced Yes/No, no O/U
        self.assertIsNotNone(by["hockey_assists"].under)
        self.assertEqual((by["goals"].kind, by["goals"].line), ("ladder", 0.5))
        self.assertEqual(by["hockey_points"].line, 1.5)
        self.assertEqual(by["shots"].kind, "main")
        # a second priced rung for the same player: exactly one main, the balanced one
        a1 = next(b for b in payload["betOffers"] if "at least 1 assists" in b["criterion"]["label"])
        a2 = copy.deepcopy(a1)
        a2["criterion"]["label"] = "Player to record at least 2 assists - Including Overtime"
        a2["outcomes"][0].update(oddsAmerican="450", line=2000)
        a2["outcomes"][1].update(oddsAmerican="-700", line=2000)
        payload["betOffers"].append(a2)
        ast = [o for o in betrivers.parse_event("nhl", payload, now=NOW) if o.market == "hockey_assists"]
        self.assertEqual(sorted(o.kind for o in ast), ["alt", "main"])
        self.assertEqual(next(o for o in ast if o.kind == "main").line, 0.5)


class Bovada(AdapterCase):
    def test_nba(self):
        self.freeze(bovada)
        calls = []
        self.patch(bovada, "get_json", _router([
            (_ends("/description/basketball/nba"), fx("bovada", "list_nba.json")),
            (_contains("/description/basketball/nba/"), fx("bovada", "event_nba.json")),
        ], calls))
        offers = self.check(bovada.fetch("nba"), "nba", 5)
        self.assertEqual(len(calls), 2)                                    # the live event is skipped
        self.assertTrue(all(c["min_interval"] == bovada._MIN_INTERVAL == 1.5 for c in calls))
        ou = [o for o in offers if o.market == "points" and o.kind in ("main", "alt")]
        self.assertEqual(len(ou), 9)                    # one nine-rung ladder, listed twice, read once
        main = [o for o in ou if o.kind == "main"]
        self.assertEqual(len(main), 1)
        self.assertEqual((main[0].line, main[0].over, main[0].under), (21.5, -110, -120))
        self.assertEqual((main[0].player, main[0].team), ("Brandon Miller", "CHA"))
        self.assertTrue(main[0].url.startswith("https://www.bovada.lv/sports/basketball/nba/"))
        rungs = [o for o in offers if o.market == "points" and o.kind == "ladder"]
        self.assertTrue(rungs and all(o.line % 1 == 0.5 for o in rungs))   # "20+" = over 19.5
        blocks = [o for o in offers if o.market == "blocks"]
        self.assertTrue(blocks and all(o.kind == "ladder" and o.line == 0.5 and o.team for o in blocks))
        self.assertTrue(any(o.market == "double_double" for o in offers))
        self.assertFalse(any("Hornets" in o.player for o in offers))      # a team total, not a player

    def test_a_refusal_part_way_keeps_what_was_read(self):
        self.freeze(bovada)
        listing = fx("bovada", "list_nba.json")
        for ev in listing[0]["events"]:
            ev["live"] = False                                             # two pages to read
        event = fx("bovada", "event_nba.json")
        pages = []

        def fake(url, headers=None, params=None, timeout=25.0, min_interval=0.35, impersonate=None):
            if url.endswith("/description/basketball/nba"):
                return copy.deepcopy(listing)
            pages.append(url)
            if len(pages) > 1:
                raise Unavailable("www.bovada.lv: HTTP 429")
            return copy.deepcopy(event)
        self.patch(bovada, "get_json", fake)
        self.patch(bovada, "stats", {"unmapped": 0})
        offers = self.check(bovada.fetch("nba"), "nba", 5)
        self.assertEqual(len(pages), 2)                                    # stopped at the refusal
        self.assertEqual(bovada.stats.get("partial"), 1)
        self.assertIn("429", bovada.stats.get("last_error", ""))
        self.assertTrue(any(o.kind == "main" for o in offers))
        # a refusal on the FIRST page is a failed run, not an empty one
        pages.clear()
        pages.append("pre")
        with self.assertRaises(Unavailable):
            bovada.fetch("nba")

    def test_cs2_best_of_one_and_handles(self):
        payload = fx("bovada", "event_cs2.json")
        offers = self.check(bovada.parse_event("cs2", copy.deepcopy(payload), now=NOW), "cs2", 2)
        self.assertTrue(all(o.market == "kills_m1" for o in offers))
        hist = next(o for o in offers if o.player == "history")           # "Allan 'history' Lawrenz"
        self.assertEqual((hist.line, hist.over, hist.under, hist.kind), (15.5, -110, -130, "main"))
        # a best-of-three ("Map 2" markets exist): the match total has no canonical key
        ev = payload[0]["events"][0]
        extra = copy.deepcopy(ev["displayGroups"][0]["markets"][0])
        extra["period"] = {"description": "Map 2"}
        extra["id"] = "map2"
        ev["displayGroups"][0]["markets"].append(extra)
        self.assertEqual(bovada.parse_event("cs2", payload, now=NOW), [])


class Kalshi(AdapterCase):
    def test_nba(self):
        self.freeze(kalshi)
        calls = []
        pts = fx("kalshi", "markets_KXNBAPTS.json")
        self.patch(kalshi, "get_json", _router([
            (lambda url, p: url.endswith("/markets") and p.get("series_ticker") == "KXNBAPTS", pts),
            (lambda url, p: url.endswith("/markets"), {"markets": [], "cursor": ""}),
        ], calls))
        offers = self.check(kalshi.fetch("nba"), "nba", 2)
        self.assertEqual(len(offers), 2)                                   # the no-ask market is skipped
        self.assertEqual(len(calls), len(kalshi._SERIES["nba"]))          # one page per series
        first = next(o for o in offers if o.line == 14.5)
        self.assertEqual((first.player, first.kind), ("Nate Ament", "ladder"))
        self.assertIsNone(first.under)
        self.assertEqual(first.over, american_from_prob(0.42))
        self.assertEqual(first.over, 138)
        self.assertEqual(first.event_id, "KXNBAPTS-26NOV23MILTOR")
        self.assertIsNone(first.start)


class PrizePicks(AdapterCase):
    def test_reads_the_shared_board(self):
        import core.prizepicks as cpp
        seen = []
        board = fx("prizepicks", "board.json")
        self.patch(cpp, "board", lambda caller="", max_age=None: seen.append(caller) or copy.deepcopy(board))
        offers = self.check(prizepicks.fetch("nba"), "nba", 2)
        self.assertEqual(seen, ["books"])
        self.assertEqual({(o.market, o.kind) for o in offers}, {("points", "standard"), ("rebounds", "goblin")})
        self.assertEqual(len(offers), 2)                # combo player, "Dunks" and NBA1Q are skipped
        ty = next(o for o in offers if o.player == "Ty Jerome")
        self.assertEqual((ty.line, ty.team, ty.opponent, ty.start), (22.5, "MEM", "CHA", "2026-11-24T00:00:00Z"))
        cs = self.check(prizepicks.parse(board, "cs2", now=NOW), "cs2", 1)
        self.assertEqual((cs[0].market, cs[0].opponent), ("kills_m1", "Imperial"))   # " MAP 1" stripped
        ten = self.check(prizepicks.parse(board, "tennis", now=NOW), "tennis", 1)
        self.assertEqual(ten[0].market, "total_games")
        self.assertIsNone(ten[0].team)
        nhl = self.check(prizepicks.parse(board, "nhl", now=NOW), "nhl", 1)
        self.assertEqual(nhl[0].market, "hockey_points")

    def test_board_unavailable_raises(self):
        import core.prizepicks as cpp
        self.patch(cpp, "board", lambda caller="", max_age=None: None)
        self.patch(cpp, "league_board", lambda *a, **k: self.fail("NBA is never asked by league"))
        with self.assertRaises(Unavailable):
            prizepicks.fetch("nba")

    @staticmethod
    def _without(board, league_name):
        """The board as PrizePicks served it on 11/24: one league left out."""
        b = copy.deepcopy(board)
        ids = {i["id"] for i in b["included"] if i.get("type") == "league"
               and (i.get("attributes") or {}).get("name") == league_name}
        b["data"] = [p for p in b["data"]
                     if ((((p.get("relationships") or {}).get("league") or {}).get("data") or {}).get("id")
                         not in ids)]
        return b

    def test_esports_league_asked_by_id_when_the_board_leaves_it_out(self):
        # FREEZE_LOG 106: on 11/24 the full board carried no CS2 while
        # projections?league_id=265 returned 80
        import core.prizepicks as cpp
        board = fx("prizepicks", "board.json")
        asked = []
        self.patch(cpp, "board", lambda caller="", max_age=None: self._without(board, "CS2"))
        self.patch(cpp, "league_board",
                   lambda lid, caller="", max_age=None: asked.append(lid) or copy.deepcopy(board))
        cs = self.check(prizepicks.fetch("cs2"), "cs2", 1)
        self.assertEqual(asked, ["265"])
        self.assertEqual(cs[0].market, "kills_m1")
        # the board has it: no extra request
        asked.clear()
        self.patch(cpp, "board", lambda caller="", max_age=None: copy.deepcopy(board))
        self.check(prizepicks.fetch("cs2"), "cs2", 1)
        self.assertEqual(asked, [])
        # the full board down: the league on its own still answers
        self.patch(cpp, "board", lambda caller="", max_age=None: None)
        self.check(prizepicks.fetch("cs2"), "cs2", 1)
        self.assertEqual(asked, ["265"])
        # both down: unavailable, as before
        self.patch(cpp, "league_board", lambda lid, caller="", max_age=None: None)
        with self.assertRaises(Unavailable):
            prizepicks.fetch("cs2")

    def test_dota2_league_name_and_single_map_lines(self):
        # PrizePicks names the league "Dota2"; "MAP 3 Kills" is its own market
        def proj(pid, stat, line):
            return {"type": "projection", "id": pid,
                    "attributes": {"line_score": line, "stat_type": stat, "odds_type": "standard",
                                   "start_time": "2026-11-24T11:00:00.000-05:00", "description": "GL MAP 3",
                                   "status": "pre_game", "is_live": False, "in_game": False},
                    "relationships": {"league": {"data": {"id": "174"}},
                                      "new_player": {"data": {"id": "p1"}}, "game": {"data": None}}}
        board = {"data": [proj("1", "MAP 3 Kills", 10.5), proj("2", "MAPS 1-2 Kills", 17.5)],
                 "included": [{"type": "league", "id": "174", "attributes": {"name": "Dota2"}},
                              {"type": "new_player", "id": "p1",
                               "attributes": {"display_name": "Satanic", "team": "Vision", "combo": False}}]}
        offers = self.check(prizepicks.parse(board, "dota2", now=NOW), "dota2", 2)
        self.assertEqual({o.market for o in offers}, {"kills_m3", "kills_m12"})
        self.assertEqual({o.opponent for o in offers}, {"GL"})
        self.assertTrue(prizepicks.has_league(board, "dota2"))
        self.assertFalse(prizepicks.has_league(board, "cs2"))


class SharedLeagueBoard(unittest.TestCase):
    """core.prizepicks.league_board: one attempt, a cache per league, the last
    good copy when PrizePicks refuses (FREEZE_LOG 106)."""

    def setUp(self):
        import core.prizepicks as cpp
        self.cpp = cpp
        p = mock.patch.dict(cpp._leagues, {}, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def test_cache_stale_and_none(self):
        cpp = self.cpp

        class R:
            def __init__(self, code, js=None):
                self.status_code, self._js = code, js

            def json(self):
                return self._js

        calls, seq = [], [R(200, {"data": [1]}), R(429), R(429)]

        def fake(url, headers=None, timeout=None):
            calls.append(url)
            return seq.pop(0)

        with mock.patch("requests.get", fake):
            self.assertEqual(cpp.league_board("265"), {"data": [1]})
            self.assertEqual(cpp.league_board("265"), {"data": [1]})        # cached: no request
            self.assertEqual(len(calls), 1)
            self.assertIn("league_id=265", calls[0])
            cpp._leagues["265"]["at"] -= cpp.LEAGUE_TTL + 1                 # expired, then refused
            self.assertEqual(cpp.league_board("265"), {"data": [1]})        # the last good copy
            self.assertEqual(len(calls), 2)
            self.assertIsNone(cpp.league_board("121"))                      # refused, nothing kept
            self.assertEqual(len(calls), 3)


class Underdog(AdapterCase):
    def test_one_payload_for_every_sport(self):
        self.freeze(underdog)
        self.patch(underdog, "_cache", {"at": 0.0, "data": None})
        calls = []
        self.patch(underdog, "get_json", _router([
            (_ends("/v1/over_under_lines"), fx("underdog", "board.json")),
        ], calls))
        nba = self.check(underdog.fetch("nba"), "nba", 1)
        nfl = self.check(underdog.fetch("nfl"), "nfl", 1)
        cs = self.check(underdog.fetch("cs2"), "cs2", 1)
        ten = self.check(underdog.fetch("tennis"), "tennis", 1)
        dota = self.check(underdog.fetch("dota2"), "dota2", 1)
        self.assertEqual(len(calls), 1)                                    # cached across sports
        lbj = nba[0]
        self.assertEqual((lbj.market, lbj.line, lbj.over, lbj.under), ("points", 16.5, 102, -125))
        self.assertEqual((lbj.team, lbj.opponent, lbj.home, lbj.away), ("PHI", "POR", "PHI", "POR"))
        self.assertEqual(len(nba), 1)                                      # "1Q Rebounds" is unmapped
        self.assertEqual((nfl[0].market, nfl[0].line), ("anytime_td", 0.5))
        self.assertEqual((cs[0].player, cs[0].market, cs[0].team, cs[0].opponent),
                         ("sjuush", "kills_m1", "Ninjas in Pyjamas", "M80"))
        self.assertEqual((ten[0].market, ten[0].opponent), ("total_games", "Stefan Vujic"))
        self.assertEqual(ten[0].player, "Tristan Schoolkate")              # "(2) " seed prefix removed
        self.assertEqual(dota[0].market, "kills_m12")
        self.assertIsNone(dota[0].under)                                   # a one-sided line


class Sleeper(AdapterCase):
    def test_lines_names_and_recent(self):
        self.patch(sleeper, "_lines", {"at": 0.0, "data": None})
        self.patch(sleeper, "_players", {})
        calls = []
        self.patch(sleeper, "get_json", _router([
            (_ends("/lines/available"), fx("sleeper", "lines.json")),
            (_ends("/players/nba"), fx("sleeper", "players_nba.json")),
            (_ends("/players/cs"), fx("sleeper", "players_cs.json")),
        ], calls))
        nba = self.check(sleeper.fetch("nba"), "nba", 2)
        self.assertEqual({o.market for o in nba}, {"points", "assists"})
        ast = next(o for o in nba if o.market == "assists")
        self.assertEqual((ast.player, ast.line, ast.team), ("Royce O'Neale", 1.5, "CHA"))
        self.assertEqual((ast.over, ast.under), (american_from_decimal("1.91"), american_from_decimal("1.67")))
        self.assertEqual((ast.over, ast.under), (-110, -149))
        cs = self.check(sleeper.fetch("cs2"), "cs2", 2)
        self.assertEqual({o.player for o in cs}, {"device"})              # the handle, not the real name
        self.assertEqual({o.market for o in cs}, {"kills_m1", "hs_m1"})
        # NFL's only fixture line is defensive "assists": unmapped, and no dictionary call for it
        self.assertEqual(sleeper.fetch("nfl"), [])
        self.assertFalse(any(c["url"].endswith("/players/nfl") for c in calls))
        self.assertEqual(sum(c["url"].endswith("/lines/available") for c in calls), 1)   # cached
        self.assertEqual(sleeper.recent("cs2", "kills_m1"),
                         {"device": [12.0, 14.0, 16.0, 13.0, 15.0, 10.0, 9.0, 12.0, 18.0, 20.0]})
        self.assertEqual(set(sleeper.recent("cs2")["device"]), {"kills_m1", "hs_m1"})


# ── game lines (fetch_games) ─────────────────────────────────────────────────
from src.books.schema import GameLine  # noqa: E402


class GameLines(AdapterCase):
    def check_games(self, lines, sport, n):
        self.assertEqual(len(lines), n)
        for g in lines:
            self.assertIsInstance(g, GameLine)
            self.assertTrue(g.ok(), g)
            self.assertEqual(g.sport, sport)
            self.assertTrue(g.home and g.away and g.event_id)
            self.assertTrue(g.start and len(g.start) == 20 and g.start.endswith("Z"), g.start)
            for p in (g.home_price, g.away_price, g.over, g.under):
                self.assertTrue(p is None or (isinstance(p, int) and not isinstance(p, bool)), p)
            if g.market == "moneyline":
                self.assertIsNone(g.line)
        # one moneyline / spread / total at most per game and book
        keys = [(g.event_id, g.market) for g in lines]
        self.assertEqual(len(keys), len(set(keys)))
        return lines

    @staticmethod
    def by(lines, home, market):
        return next(g for g in lines if g.home == home and g.market == market)

    # Pinnacle
    def test_pinnacle_nba_main_lines_only_and_shared_payload(self):
        self.freeze(pinnacle)
        calls = []
        self.patch(pinnacle, "get_json", _router([
            (_contains("/leagues/487/matchups"), fx("pinnacle", "games_matchups_nba.json")),
            (_contains("/leagues/487/markets/straight"), fx("pinnacle", "games_straight_nba.json")),
        ], calls))
        lines = self.check_games(pinnacle.fetch_games("nba"), "nba", 6)   # 2 games x 3; alts/team totals/1H out
        sp = self.by(lines, "New Orleans Pelicans", "spread")
        self.assertEqual((sp.away, sp.line, sp.home_price, sp.away_price), ("Phoenix Suns", 3.5, -111, 100))
        ml = self.by(lines, "New Orleans Pelicans", "moneyline")
        self.assertEqual((ml.home_price, ml.away_price), (130, -144))
        tot = self.by(lines, "New Orleans Pelicans", "total")
        self.assertEqual((tot.line, tot.over, tot.under), (233.0, 100, -113))
        self.assertEqual(sp.start, "2026-11-24T01:10:00Z")
        pinnacle.fetch("nba")                                               # props read the same payloads
        self.assertEqual(len(calls), 2)

    def test_pinnacle_nhl_skips_the_daily_total_novelty(self):
        lines = self.check_games(pinnacle.parse_games("nhl", fx("pinnacle", "games_matchups_nhl.json"),
                                                      fx("pinnacle", "games_straight_nhl.json"), now=NOW), "nhl", 3)
        self.assertFalse(any("Goals" in g.home for g in lines))
        self.assertEqual(self.by(lines, "Edmonton Oilers", "spread").line, 1.5)

    def test_pinnacle_cs2_leagues_by_name(self):
        self.freeze(pinnacle)
        calls = []
        self.patch(pinnacle, "get_json", _router([
            (_contains("/sports/12/leagues"), fx("pinnacle", "leagues_esports.json")),
            (_contains("/leagues/301696/matchups"), fx("pinnacle", "games_matchups_cs2.json")),
            (_contains("/leagues/301696/markets/straight"), fx("pinnacle", "games_straight_cs2.json")),
        ], calls))
        lines = self.check_games(pinnacle.fetch_games("cs2"), "cs2", 2)
        self.assertTrue(all(g.market == "moneyline" for g in lines))       # best-of-ones: match winner only
        self.assertFalse(any("238902" in c["url"] for c in calls))         # the Dota 2 league is not read
        self.assertEqual(pinnacle.fetch("cs2"), [])                        # no CS2 player props

    # DraftKings
    def test_draftkings_games_from_the_league_payload(self):
        self.freeze(draftkings)
        calls = []
        self.patch(draftkings, "get_json", _router([
            (_contains("/categories/1215/subcategories/12488"), fx("draftkings", "sub_nba_points.json")),
            (_contains("/categories/583/subcategories/5001"), fx("draftkings", "sub_nba_pra.json")),
            (_ends("/leagues/42648"), fx("draftkings", "league_nba.json")),
        ], calls))
        lines = self.check_games(draftkings.fetch_games("nba"), "nba", 6)
        self.assertTrue(all(c["impersonate"] is True for c in calls))
        sp = self.by(lines, "CHA Hornets", "spread")
        self.assertEqual((sp.away, sp.line, sp.home_price, sp.away_price), ("MEM Grizzlies", 2.5, -104, -116))
        self.assertEqual(self.by(lines, "PHI 76ers", "spread").line, -2.5)
        tot = self.by(lines, "CHA Hornets", "total")
        self.assertEqual((tot.line, tot.over, tot.under), (212.5, -106, -115))
        draftkings.fetch("nba")
        self.assertEqual(sum(c["url"].endswith("/leagues/42648") for c in calls), 1)   # shared

    def test_draftkings_puck_line_is_the_spread(self):
        lines = self.check_games(draftkings.parse_games("nhl", fx("draftkings", "league_nhl.json"), now=NOW),
                                 "nhl", 6)
        pl = self.by(lines, "NJ Devils", "spread")
        self.assertEqual((pl.line, pl.home_price, pl.away_price), (-1.5, 124, -148))

    # BetRivers (Kambi)
    def test_betrivers_games_from_the_combined_listing(self):
        self.freeze(betrivers)
        calls = []
        self.patch(betrivers, "get_json", _router([
            (_contains("/listView/basketball/nba/"), fx("betrivers", "list_nba.json")),
            (_contains("/betoffer/event/"), fx("betrivers", "event_nba.json")),
        ], calls))
        lines = self.check_games(betrivers.fetch_games("nba"), "nba", 3)   # the STARTED event is skipped
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["params"].get("useCombined"), "true")
        sp = self.by(lines, "PHI 76ers", "spread")
        self.assertEqual((sp.away, sp.line, sp.home_price, sp.away_price), ("POR Trail Blazers", -1.5, -105, -118))
        tot = self.by(lines, "PHI 76ers", "total")
        self.assertEqual((tot.line, tot.over, tot.under), (230.5, -110, -112))
        betrivers.fetch("nba")                                              # props reuse the listing
        self.assertEqual(sum("/listView/" in c["url"] for c in calls), 1)

    def test_betrivers_nfl_moneyline_labels_1_2_map_by_participant(self):
        lines = self.check_games(betrivers.parse_games("nfl", fx("betrivers", "list_nfl.json"), now=NOW), "nfl", 3)
        ml = self.by(lines, "WAS Commanders", "moneyline")
        self.assertEqual((ml.home_price, ml.away_price), (245, -315))
        self.assertEqual(self.by(lines, "WAS Commanders", "spread").line, 6.5)

    # Bovada
    def test_bovada_games_from_the_listing(self):
        self.freeze(bovada)
        calls = []
        self.patch(bovada, "get_json", _router([
            (_ends("/description/basketball/nba"), fx("bovada", "list_nba.json")),
            (_contains("/description/basketball/nba/"), fx("bovada", "event_nba.json")),
        ], calls))
        lines = self.check_games(bovada.fetch_games("nba"), "nba", 3)      # the live event is skipped
        self.assertEqual(len(calls), 1)                                     # no event pages
        self.assertEqual(calls[0]["min_interval"], 1.5)
        sp = self.by(lines, "Charlotte Hornets", "spread")
        self.assertEqual((sp.away, sp.line, sp.home_price, sp.away_price), ("Memphis Grizzlies", 3.0, -115, -105))
        self.assertTrue(sp.url.startswith("https://www.bovada.lv/sports/basketball/nba/"))
        tot = self.by(lines, "Charlotte Hornets", "total")
        self.assertEqual((tot.line, tot.over, tot.under), (213.0, -110, -110))   # period Game, not 1H
        bovada.fetch("nba")                                                 # props reuse the listing
        self.assertEqual(sum(c["url"].endswith("/description/basketball/nba") for c in calls), 1)

    def test_bovada_nhl_skips_the_goals_novelty(self):
        lines = self.check_games(bovada.parse_games("nhl", fx("bovada", "list_nhl.json"), now=NOW), "nhl", 3)
        self.assertFalse(any("Goals" in g.home or "Goals" in g.away for g in lines))
        pl = self.by(lines, "New Jersey Devils", "spread")
        self.assertEqual((pl.away, pl.line, pl.home_price, pl.away_price), ("Columbus Blue Jackets", -1.5, 127, -147))

    def test_bovada_cs2_match_lines_not_map_one_rounds(self):
        lines = self.check_games(bovada.parse_games("cs2", fx("bovada", "list_cs2.json"), now=NOW), "cs2", 3)
        bo1 = [g for g in lines if g.home == "9Z Globant"]
        self.assertEqual([g.market for g in bo1], ["moneyline"])           # Map 1 round spread/total out
        sp = self.by(lines, "MASONIC", "spread")                            # a best-of-three: maps
        self.assertEqual((sp.line, sp.home_price, sp.away_price), (-1.5, 150, -200))


if __name__ == "__main__":
    unittest.main()
