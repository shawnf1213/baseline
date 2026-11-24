"""The books layer's merge (FREEZE_LOG 104): every book's offers -> one row per prop.

Pins:
  * group(): the consensus line, the sharp no-vig fair price (Pinnacle weighted
    double), best prices and EV at the consensus line only, "better line" books,
    a ladder rung counted as an OVER at the consensus line, DFS standard lines
    kept without a price, undated rows joining their dated group;
  * collect(): one book raising or serving a challenge costs only that book;
  * arbitrage() / middles();
  * store: a line move is written once, an unchanged poll writes nothing, a
    restart does not re-write every line, history comes back per book.

    cd backend && python -m unittest tests.test_books_aggregate -v

No network and no Postgres.
"""
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from src.books import aggregate, schema, store  # noqa: E402
from src.books.http import Blocked  # noqa: E402
from src.books.schema import Offer  # noqa: E402

START = "2026-11-24T00:30:00Z"


def O(book, line, over=None, under=None, kind="main", player="Luka Dončić", market="points",
      sport="nba", start=START):
    return Offer(book=book, sport=sport, market=market, player=player, line=line, over=over,
                 under=under, kind=kind, start=start)


class Names(unittest.TestCase):
    def test_player_key(self):
        k = schema.player_key
        self.assertEqual(k("Luka Dončić"), k("Luka Doncic"))
        self.assertEqual(k("Jaren Jackson Jr."), "jaren jackson")
        self.assertEqual(k("P.J. Washington"), k("PJ Washington"))
        self.assertEqual(k("ZywOo"), "zywoo")
        self.assertEqual(k("Shai Gilgeous-Alexander"), "shai gilgeous alexander")

    def test_prices(self):
        self.assertEqual(schema.american_from_decimal(1.78), -128)
        self.assertEqual(schema.american_from_decimal(2.04), 104)
        self.assertIsNone(schema.american_from_decimal(1.0))
        self.assertEqual(schema.parse_american("−127"), -127)
        self.assertEqual(schema.parse_american("+105"), 105)
        self.assertEqual(schema.parse_american("EVEN"), 100)
        self.assertEqual(schema.american_from_prob(0.55), -122)
        self.assertEqual(schema.american_from_prob(0.40), 150)

    def test_offer_ok(self):
        self.assertTrue(O("draftkings", 30.5, -110, -110).ok())
        self.assertFalse(O("draftkings", 30.5, -110, -110, market="nonsense").ok())
        self.assertFalse(O("draftkings", None, -110, -110).ok())
        self.assertTrue(O("prizepicks", 30.5, kind="standard").ok())   # DFS line, no price
        self.assertFalse(O("draftkings", 30.5).ok())                    # no price, not DFS


class Group(unittest.TestCase):
    def setUp(self):
        self.offers = [
            O("pinnacle", 30.5, -115, -105),
            O("draftkings", 30.5, -120, +100),
            O("fanduel", 30.5, -112, -108),
            O("betrivers", 31.5, +105, -125),
            O("underdog", 29.5, -105, -115),
            O("prizepicks", 30.5, kind="standard"),
            O("prizepicks", 27.5, kind="goblin"),
            O("kalshi", 30.5, -110, None, kind="ladder"),
            O("kalshi", 34.5, +160, None, kind="ladder"),
            O("draftkings", 32.5, +130, -160, kind="alt"),
        ]
        self.g = aggregate.group(self.offers)

    def test_one_row(self):
        self.assertEqual(len(self.g), 1)
        g = self.g[0]
        self.assertEqual(g["line"], 30.5)                     # four books at 30.5
        self.assertEqual(g["player"], "Luka Dončić")          # the sharp book's spelling
        self.assertEqual(g["n_books"], 7)
        self.assertEqual(g["books"]["draftkings"]["line"], 30.5)
        self.assertEqual([a["line"] for a in g["books"]["draftkings"]["alts"]], [32.5])
        self.assertEqual(g["books"]["prizepicks"]["kind"], "standard")
        self.assertIsNone(g["books"]["prizepicks"]["over"])
        self.assertIsNone(g["books"]["kalshi"]["line"])        # ladder-only: no main

    def test_fair_weights_pinnacle(self):
        from core.odds import devig_two_way
        g = self.g[0]
        pin, _ = devig_two_way(-115, -105)
        dk, _ = devig_two_way(-120, 100)
        fd, _ = devig_two_way(-112, -108)
        want = (2 * pin + dk + fd) / 4                       # betrivers is at 31.5: not used
        self.assertAlmostEqual(g["fair"]["over"], round(want, 4), places=4)
        self.assertEqual(g["fair"]["from"], ["pinnacle", "draftkings", "fanduel"])

    def test_best_and_ev_at_consensus_only(self):
        g = self.g[0]
        # best OVER at 30.5: kalshi rung -110 beats fanduel -112 / pinnacle -115 / dk -120
        self.assertEqual(g["best"]["over"]["book"], "kalshi")
        self.assertEqual(g["best"]["over"]["price"], -110)
        self.assertEqual(g["best"]["under"], {"book": "draftkings", "price": 100})
        self.assertNotIn("betrivers", g["ev"])                # a different line is a different bet
        self.assertNotIn("underdog", g["ev"])
        ev = g["ev"]["draftkings"]["under"]["ev"]
        self.assertAlmostEqual(ev, round(g["fair"]["under"] * 2.0 - 1.0, 4), places=4)

    def test_better_lines(self):
        g = self.g[0]
        self.assertEqual(g["better"]["over"], ["underdog"])  # 29.5 OVER beats 30.5
        self.assertEqual(g["better"]["under"], ["betrivers"])  # 31.5 UNDER beats 30.5

    def test_undated_joins_dated(self):
        offers = [O("pinnacle", 30.5, -110, -110), O("sleeper", 30.5, -105, -125, start=None)]
        g = aggregate.group(offers)
        self.assertEqual(len(g), 1)
        self.assertEqual(set(g[0]["books"]), {"pinnacle", "sleeper"})

    def test_markets_and_players_split(self):
        offers = [O("pinnacle", 30.5, -110, -110), O("pinnacle", 8.5, -110, -110, market="rebounds"),
                  O("pinnacle", 20.5, -110, -110, player="Kyrie Irving")]
        self.assertEqual(len(aggregate.group(offers)), 3)

    def test_no_sharp_no_fair(self):
        g = aggregate.group([O("underdog", 30.5, -110, -120), O("sleeper", 30.5, -105, -125)])[0]
        self.assertIsNone(g["fair"])
        self.assertEqual(g["ev"], {})
        self.assertIsNone(g["fair_book"])                     # no sportsbook at all
        self.assertEqual(g["ev_book"], {})
        self.assertEqual(g["best"]["over"]["book"], "sleeper")

    def test_book_fair_when_no_sharp_book(self):
        # FREEZE_LOG 106 (CS2): Bovada's two-way price sets fair_book / ev_book;
        # fair / ev stay sharp-only, so the Pro +EV feed is unchanged
        from core.odds import devig_two_way
        offers = [O("bovada", 14.5, 100, -140, sport="cs2", market="kills_m1", player="Brollan"),
                  O("underdog", 14.5, -112, -112, sport="cs2", market="kills_m1", player="Brollan"),
                  O("prizepicks", 14.5, kind="standard", sport="cs2", market="kills_m1", player="Brollan")]
        g = aggregate.group(offers)[0]
        self.assertIsNone(g["fair"])
        self.assertEqual(g["ev"], {})
        po, _ = devig_two_way(100, -140)
        self.assertEqual(g["fair_book"], {"over": round(po, 4), "under": round(1 - po, 4), "from": ["bovada"]})
        ud = g["ev_book"]["underdog"]["under"]
        self.assertAlmostEqual(ud["ev"], round(g["fair_book"]["under"] * (1 + 100 / 112) - 1, 4), places=4)
        self.assertNotIn("prizepicks", g["ev_book"])          # a pick'em line has no price
        self.assertEqual(aggregate.best_ev([g], min_ev=-1.0), [])
        # a sharp book at the line: fair from it, no fair_book
        g2 = aggregate.group(offers + [O("pinnacle", 14.5, -110, -110, sport="cs2", market="kills_m1",
                                         player="Brollan")])[0]
        self.assertEqual(g2["fair"]["from"], ["pinnacle"])
        self.assertIsNone(g2["fair_book"])
        self.assertEqual(g2["ev_book"], {})


class Feeds(unittest.TestCase):
    def test_arbitrage(self):
        offers = [O("pinnacle", 30.5, +110, -130), O("draftkings", 30.5, -130, +115)]
        arbs = aggregate.arbitrage(aggregate.group(offers))
        self.assertEqual(len(arbs), 1)
        self.assertEqual(arbs[0]["over"]["book"], "pinnacle")
        self.assertEqual(arbs[0]["under"]["book"], "draftkings")
        self.assertGreater(arbs[0]["margin"], 0)

    def test_no_arb_when_vig(self):
        offers = [O("pinnacle", 30.5, -110, -110), O("draftkings", 30.5, -115, -105)]
        self.assertEqual(aggregate.arbitrage(aggregate.group(offers)), [])

    def test_middles(self):
        offers = [O("bovada", 28.5, -110, -110), O("betrivers", 31.5, -110, -110),
                  O("pinnacle", 30.5, -110, -110)]
        m = aggregate.middles(aggregate.group(offers))
        self.assertEqual(len(m), 1)
        self.assertEqual((m[0]["over"]["book"], m[0]["under"]["book"], m[0]["gap"]),
                         ("bovada", "betrivers", 3.0))

    def test_pickem_and_exchange_never_arb_or_middle(self):
        # a pick'em leg cannot be bet alone; a Kalshi ask is thin and pays a fee
        offers = [O("pinnacle", 30.5, -130, +110), O("underdog", 30.5, +125, -160),
                  O("kalshi", 30.5, +120, None, kind="ladder"), O("sleeper", 27.5, -110, -110)]
        g = aggregate.group(offers)
        self.assertEqual(aggregate.arbitrage(g), [])
        self.assertEqual(aggregate.middles(g), [])
        ev = aggregate.best_ev(g, min_ev=-1)
        self.assertEqual({r["book"]: r["kind"] for r in ev}["underdog"], "dfs")

    def test_best_ev(self):
        offers = [O("pinnacle", 30.5, -110, -110), O("draftkings", 30.5, +120, -150)]
        rows = aggregate.best_ev(aggregate.group(offers), min_ev=0.01)
        self.assertEqual(rows[0]["book"], "draftkings")
        self.assertEqual(rows[0]["side"], "over")
        self.assertEqual(rows[0]["price"], 120)


class Collect(unittest.TestCase):
    def _mod(self, fn, sports=("nba",)):
        return types.SimpleNamespace(SPORTS=sports, fetch=fn)

    def test_isolation(self):
        def ok(_s):
            return [O("pinnacle", 30.5, -110, -110), O("pinnacle", None, -110, -110)]

        def boom(_s):
            raise RuntimeError("payload changed")

        def wall(_s):
            raise Blocked("example.com: cloudflare challenge (HTTP 403)")

        mods = [("pinnacle", self._mod(ok)), ("bovada", self._mod(boom)), ("caesars", self._mod(wall))]
        with mock.patch.object(aggregate, "available", return_value=mods):
            res = aggregate.collect("nba")
        self.assertEqual(len(res["offers"]), 1)
        st = res["status"]
        self.assertTrue(st["pinnacle"]["ok"])
        self.assertEqual(st["pinnacle"]["dropped"], 1)
        self.assertFalse(st["bovada"]["ok"])
        self.assertIn("payload changed", st["bovada"]["error"])
        self.assertTrue(st["caesars"]["blocked"])

    def test_timeout_is_recorded(self):
        import time as _t

        def slow(_s):
            _t.sleep(2)
            return []

        with mock.patch.object(aggregate, "available", return_value=[("slow", self._mod(slow))]):
            res = aggregate.collect("nba", timeout=0.2)
        self.assertEqual(res["status"]["slow"]["error"], "timed out")


class Feed(unittest.TestCase):
    """feed.windows / feed.cards: the hit windows at the consensus line and our
    row joined on (player, market) — game logs and boards mocked."""

    GAMES = ([{"date": f"2026-11-{20 - i:02d}", "label": f"11/{20 - i}", "opponent": "BOS" if i % 4 == 0 else "NYK",
               "home": True, "season": "2026-27", "wl": "W", "min": 34, "value": v}
              for i, v in enumerate([31, 28, 35, 22, 33, 30, 29, 36, 25, 32])]
             + [{"date": "2026-04-01", "label": "4/1", "opponent": "BOS", "home": False, "season": "2025-26",
                 "wl": "L", "min": 30, "value": 20}])

    def setUp(self):
        from src.books import feed
        self.feed = feed
        feed._memo.clear()

    def test_windows(self):
        from nba import hitrate as NH
        with mock.patch.object(NH, "_raw", return_value=[1]), \
             mock.patch.object(NH, "prop_games", return_value=self.GAMES):
            w = self.feed.windows("nba", "Luka Doncic", "points", 30.5, "BOS")
        self.assertEqual((w["l5"]["hit"], w["l5"]["n"]), (3, 5))        # 31 35 33 over; 28 22 under
        self.assertEqual(w["l10"]["n"], 10)
        self.assertEqual(w["l20"]["n"], 11)                              # all we hold
        self.assertEqual(w["h2h"]["n"], 4)                               # 3 this season + 1 last
        self.assertEqual(w["szn"]["n"], 10)
        self.assertEqual(len(w["games"]), 11)
        self.assertIsNone(self.feed.windows("nba", "x", "nonsense", 30.5))
        self.assertIsNone(self.feed.windows("cs2", "x", "kills_m12", 30.5))

    def test_cards_join(self):
        g = aggregate.group([O("pinnacle", 30.5, -110, -110), O("pinnacle", 8.5, -110, -110, market="rebounds")])
        mine = {(schema.player_key("Luka Doncic"), "points"): {"projection": 33.0, "line": 30.5, "lean": "OVER",
                                                                 "edge": 2.5, "confidence": 66, "opponent": "BOS",
                                                                 "book": "prizepicks"}}
        with mock.patch.object(self.feed, "ours", return_value=mine), \
             mock.patch.object(self.feed, "windows", return_value={"l5": {"hit": 3, "n": 5, "pct": 60}}) as w:
            cards = self.feed.cards("nba", g)
        by = {c["market"]: c for c in cards}
        self.assertEqual(by["points"]["ours"]["projection"], 33.0)
        self.assertIsNone(by["rebounds"]["ours"])
        self.assertEqual(w.call_args_list[0].args[4], "BOS")           # our opponent is used


class Games(unittest.TestCase):
    def test_group_games(self):
        from src.books.schema import GameLine as GL
        lines = [
            GL("pinnacle", "nba", "moneyline", "Los Angeles Lakers", "Boston Celtics", home_price=-150, away_price=130, start=START),
            GL("draftkings", "nba", "moneyline", "LA Lakers", "Boston Celtics", home_price=-145, away_price=125, start=START),
            GL("pinnacle", "nba", "spread", "Los Angeles Lakers", "Boston Celtics", line=-3.5, home_price=-108, away_price=-102, start=START),
            GL("draftkings", "nba", "spread", "LA Lakers", "Boston Celtics", line=-3.5, home_price=-110, away_price=-110, start=START),
            GL("bovada", "nba", "spread", "Los Angeles Lakers", "Boston Celtics", line=-4.0, home_price=-110, away_price=-110, start=START),
            GL("pinnacle", "nba", "total", "Los Angeles Lakers", "Boston Celtics", line=228.5, over=-105, under=-105, start=START),
        ]
        g = aggregate.group_games(lines)
        self.assertEqual(len(g), 1)
        m = g[0]["markets"]
        self.assertEqual(m["moneyline"]["best"]["home"], {"book": "draftkings", "price": -145})
        self.assertEqual(m["spread"]["line"], -3.5)
        self.assertEqual(m["spread"]["best"]["away"], {"book": "pinnacle", "price": -102})
        self.assertIn("bovada", m["spread"]["books"])        # shown, but not best at a different number
        self.assertEqual(m["total"]["fair"]["over"], 0.5)
        self.assertEqual(m["moneyline"]["fair"]["from"], ["pinnacle", "draftkings"])

    def test_esports_sides_align(self):
        from src.books.schema import GameLine as GL
        lines = [GL("pinnacle", "cs2", "moneyline", "Team Vitality", "NAVI", home_price=-200, away_price=160, start=START),
                 GL("bovada", "cs2", "moneyline", "NAVI", "Vitality", home_price=150, away_price=-190, start=START)]
        g = aggregate.group_games(lines)
        self.assertEqual(len(g), 1)
        books = g[0]["markets"]["moneyline"]["books"]
        # both books' prices land on the same team
        self.assertEqual({books["pinnacle"]["home"], books["bovada"]["home"]} <= {-200, -190, 160, 150}, True)
        side_of_vitality = [k for k in ("home", "away") if books["pinnacle"][k] == -200][0]
        self.assertEqual(books["bovada"][side_of_vitality], -190)


class AccountFeatures(unittest.TestCase):
    """/api/auth/me features: the revamp for every member (FREEZE_LOG 107);
    with REVAMP_MEMBERS=0, the owner and REVAMP_ACCOUNTS only (FREEZE_LOG 104)."""

    def test_every_member_sees_the_revamp(self):
        import main as _main
        from src import discord_auth
        with mock.patch.object(discord_auth, "OWNER_DISCORD_IDS", {"111"}), \
             mock.patch.dict(os.environ, {"REVAMP_ACCOUNTS": "", "REVAMP_MEMBERS": "1"}, clear=False):
            self.assertEqual(_main._account_features({"sub": "333"}, {"active": True}), ["revamp"])
            self.assertEqual(_main._account_features({"sub": "a@b.com"}, {"active": True}), ["revamp"])
            self.assertEqual(_main._account_features({"sub": "333"}, {"active": False}), [])   # preview
            self.assertEqual(_main._account_features({"sub": "333"}), [])
            self.assertEqual(_main._account_features({"sub": "111"}, {"active": False}), ["revamp"])

    def test_who_sees_the_revamp(self):
        import main as _main
        from src import discord_auth
        with mock.patch.object(discord_auth, "OWNER_DISCORD_IDS", {"111"}), \
             mock.patch.dict(os.environ, {"REVAMP_ACCOUNTS": "Someone@Example.com, 222",
                                          "REVAMP_MEMBERS": "0"}, clear=False):
            self.assertEqual(_main._account_features({"sub": "333"}, {"active": True}), [])  # rolled back
            self.assertEqual(_main._account_features({"sub": "111"}), ["revamp"])        # owner
            self.assertEqual(_main._account_features({"sub": "222"}), ["revamp"])
            self.assertEqual(_main._account_features({"sub": "someone@example.com"}), ["revamp"])
            self.assertEqual(_main._account_features({"sub": "333"}), [])
            self.assertEqual(_main._account_features({}), [])
        with mock.patch.object(discord_auth, "OWNER_DISCORD_IDS", {"111"}), \
             mock.patch.dict(os.environ, {"REVAMP_ACCOUNTS": "", "REVAMP_OWNERS": "0",
                                          "REVAMP_MEMBERS": "0"}, clear=False):
            self.assertEqual(_main._account_features({"sub": "111"}), [])


class PricedOurs(unittest.TestCase):
    """FREEZE_LOG 107: the Board's lean comes from the model on every line the
    NBA / NFL scans priced, not only the published plays."""

    def test_every_priced_line_and_the_published_row_wins(self):
        from src import database
        from src.books import feed
        nba = [{"player": "Luka Doncic", "prop": "pts", "line": 30.5, "projection": 32.1, "lean": "over",
                "confidence": 61.0, "book": "underdog", "status": "pending", "opponent": "MIN"},
               {"player": "Luka Doncic", "prop": "pts", "line": 31.5, "projection": 32.1, "lean": "OVER",
                "confidence": 58.0, "book": "prizepicks", "status": "pending"},
               {"player": "Kyrie Irving", "prop": "ast", "line": 5.5, "projection": 4.9, "lean": "UNDER",
                "confidence": 57.0, "book": "prizepicks", "status": "graded"}]            # settled: not shown
        nfl = [{"player": "Josh Allen", "prop_type": "pass_yards", "line": 245.5, "model_projection": 262.0,
                "lean": "OVER", "confidence": 63.0, "book": "prizepicks", "status": "pending",
                "kickoff": "2026-11-26T18:00:00Z"}]
        def fake(prefix, limit=50000):
            if prefix.startswith("nbapp:"):
                return nba
            return nfl if prefix.startswith("nflpp:") else []
        with mock.patch.object(database, "cache_values_with_prefix", fake), \
             mock.patch.object(feed, "_memo", feed.H.Memo(300)), \
             mock.patch.object(feed, "_published_ours", lambda s: {}):
            got = feed._priced_ours("nba")
            self.assertEqual(set(got), {("luka doncic", "points")})
            self.assertEqual((got[("luka doncic", "points")]["book"], got[("luka doncic", "points")]["line"]),
                             ("prizepicks", 31.5))                        # PrizePicks first, as published
            self.assertEqual(got[("luka doncic", "points")]["edge"], 0.6)
            g2 = feed._priced_ours("nfl")
            self.assertEqual(g2[("josh allen", "pass_yds")]["projection"], 262.0)
            self.assertEqual(g2[("josh allen", "pass_yds")]["tipoff"], "2026-11-26T18:00:00Z")
        with mock.patch.object(feed, "_published_ours", lambda s: {("luka doncic", "points"): {"line": 29.5}}), \
             mock.patch.object(feed, "_priced_ours", lambda s: {("luka doncic", "points"): {"line": 31.5},
                                                                 ("kyrie irving", "assists"): {"line": 5.5}}):
            mine = feed.ours("nba")
            self.assertEqual(mine[("luka doncic", "points")]["line"], 29.5)   # the published play wins
            self.assertIn(("kyrie irving", "assists"), mine)


class Store(unittest.TestCase):
    def setUp(self):
        self.eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                                 poolclass=StaticPool)
        store.bind(self.eng)

    def tearDown(self):
        store.bind(None)

    def test_moves_written_once(self):
        g1 = aggregate.group([O("pinnacle", 30.5, -110, -110), O("draftkings", 30.5, -115, -105)])
        self.assertEqual(store.record_moves("nba", g1, at=1000.0), 2)
        self.assertEqual(store.record_moves("nba", g1, at=1300.0), 0)        # unchanged
        g2 = aggregate.group([O("pinnacle", 31.5, -110, -110), O("draftkings", 30.5, -115, -105)])
        self.assertEqual(store.record_moves("nba", g2, at=1600.0), 1)        # only pinnacle moved
        import time as _t
        with mock.patch.object(_t, "time", return_value=2000.0):
            h = store.history("nba", schema.player_key("Luka Doncic"), "points", since_hours=1)
        self.assertEqual([r["line"] for r in h["pinnacle"]], [30.5, 31.5])
        self.assertEqual(len(h["draftkings"]), 1)

    def test_restart_does_not_rewrite(self):
        import time as _t
        now = _t.time()
        g = aggregate.group([O("pinnacle", 30.5, -110, -110)])
        self.assertEqual(store.record_moves("nba", g, at=now), 1)
        store._last.clear()          # a restart forgets the in-process state
        store._primed.clear()
        self.assertEqual(store.record_moves("nba", g, at=now + 300), 0)

    def test_no_db_is_noop(self):
        store.bind(None)
        with mock.patch.object(store, "_engine", return_value=None):
            self.assertEqual(store.record_moves("nba", [], at=1.0), 0)
            self.assertEqual(store.history("nba", "x", "points"), {})




class EsportsNames(unittest.TestCase):
    def test_handles_merge(self):
        offers = [O("sleeper", 38.5, -120, -110, player="device", market="kills_m12", sport="cs2"),
                  O("underdog", 38.5, -112, -112, player="dev1ce", market="kills_m12", sport="cs2"),
                  O("prizepicks", 38.5, kind="standard", player="Dev1ce", market="kills_m12", sport="cs2")]
        g = aggregate.group(offers)
        self.assertEqual(len(g), 1)
        self.assertEqual(set(g[0]["books"]), {"sleeper", "underdog", "prizepicks"})

    def test_team_sports_untouched(self):
        self.assertEqual(schema.group_key("nba", "luka doncic"), "luka doncic")
        self.assertEqual(schema.group_key("cs2", "s1mple"), "simple")


class FantasyPerBook(unittest.TestCase):
    def test_each_apps_fantasy_is_its_own_row(self):
        offers = [O("prizepicks", 39.5, kind="standard", market="fantasy"),
                  O("underdog", 35.0, -112, -112, market="fantasy"),
                  O("sleeper", 35.5, -128, -105, market="fantasy"),
                  O("pinnacle", 30.5, -110, -110)]
        g = {r["market"]: r for r in aggregate.group(offers)}
        self.assertEqual(set(g), {"fantasy:prizepicks", "fantasy:underdog", "fantasy:sleeper", "points"})
        self.assertEqual(g["fantasy:underdog"]["line"], 35.0)
        self.assertIn("(Underdog)", g["fantasy:underdog"]["market_label"])

    def test_ours_joins_only_its_own_app(self):
        from src.books import feed
        g = aggregate.group([O("prizepicks", 39.5, kind="standard", market="fantasy"),
                             O("underdog", 35.0, -112, -112, market="fantasy")])
        mine = {(schema.player_key("Luka Doncic"), "fantasy"): {"projection": 41.0, "line": 39.5, "lean": "OVER",
                                                                  "edge": 1.5, "confidence": 60, "book": "prizepicks"}}
        with mock.patch.object(feed, "ours", return_value=mine),              mock.patch.object(feed, "windows", return_value=None):
            cards = {c["market"]: c for c in feed.cards("nba", g)}
        self.assertIsNotNone(cards["fantasy:prizepicks"]["ours"])
        self.assertIsNone(cards["fantasy:underdog"]["ours"])


class DotaSeries(unittest.TestCase):
    """dota_logs: tournament games back to back form a series; maps 1+2 = the
    first two games; a one-game series and pub games are left out."""

    def test_series_and_maps_1_2(self):
        from src.books import dota_logs as D
        h = 3600
        g = lambda t, k, lobby=1, mode=2: {"start_time": t, "kills": k, "lobby_type": lobby, "game_mode": mode}
        matches = [g(0, 5), g(1 * h, 7), g(2 * h, 9),            # a three-game series: maps 1+2 = 12
                   g(30 * h, 3), g(31 * h, 4),                   # a two-game series: 7
                   g(60 * h, 10),                                # one game: no maps-1+2 value
                   g(61 * h, 50, lobby=0, mode=22)]              # a pub game: ignored
        with mock.patch.object(D, "_matches", return_value=matches),              mock.patch.object(D, "account_id", return_value=123):
            vals = D.games("Yatoro", "kills_m12")
        self.assertEqual([v["value"] for v in vals], [7, 12])   # newest first
        self.assertEqual(vals[1]["games"], 3)


if __name__ == "__main__":
    unittest.main()


class FeedRank(unittest.TestCase):
    def test_ours_then_value_then_books(self):
        from src.books import feed
        offers = [O("pinnacle", 30.5, -110, -110, player="A Player"),                       # fair, no value
                  O("pinnacle", 20.5, -110, -110, player="B Player"), O("draftkings", 20.5, +120, -150, player="B Player"),
                  O("underdog", 10.5, -110, -110, player="C Player")]                        # ours below
        g = aggregate.group(offers)
        mine = {(schema.player_key("C Player"), "points"): {"projection": 12}}
        order = [r["player"] for r in feed.rank(g, mine)]
        self.assertEqual(order[0], "C Player")              # our priced prop first
        self.assertEqual(order[1], "B Player")              # then the +EV price


class StaleWhileRevalidate(unittest.TestCase):
    def test_stale_board_answers_at_once(self):
        import time as _t
        from src.books import jobs
        old = {"sport": "nba", "groups": [{"x": 1}], "status": {}, "at": _t.time() - 600, "n_offers": 1}
        jobs._boards["nba"] = old
        calls = []
        with mock.patch.object(jobs, "refresh", side_effect=lambda s: calls.append(s) or old):
            got = jobs.board("nba")
            _t.sleep(0.2)
        self.assertIs(got, old)                       # no wait for the books
        self.assertEqual(calls, ["nba"])              # refreshed behind the answer
        jobs._boards.pop("nba", None)


class TennisWindows(unittest.TestCase):
    """feed._tennis_windows: the prop page's own history on the board — on the
    match's surface, H2H by opponent, this year as SZN."""

    def test_surface_h2h_season(self):
        from src.books import feed
        feed._memo.clear()
        import time as _t
        y = _t.gmtime().tm_year
        matches = ([{"surface": "Clay", "date": f"{y}-10-{20 - i:02d}", "opponent_name": "Nadia Podoroska" if i == 0 else f"Opp {i}",
                     "aces": a} for i, a in enumerate([6, 2, 5, 7, 1, 8, 3, 6, 9, 4])]
                   + [{"surface": "Hard", "date": f"{y - 1}-08-01", "opponent_name": "Nadia Podoroska", "aces": 12}])
        o = {"player_id": "123", "tour": "WTA", "surface": "clay", "opponent": "Nadia Podoroska", "line": 4.5}
        from src import features as F
        with mock.patch.object(F, "get_player_stats_by_surface", return_value={"all_matches": matches}):
            w = feed._tennis_windows("Leyre Romero Gormaz", "aces", 4.5, o)
        self.assertEqual((w["l5"]["hit"], w["l5"]["n"]), (3, 5))     # 6 2 5 7 1 -> three over 4.5
        self.assertEqual(w["l10"]["n"], 10)
        self.assertEqual(w["h2h"]["n"], 2)                            # clay this year + hard last year
        self.assertEqual(w["szn"]["n"], 10)                           # this calendar year only
        self.assertEqual(w["surface"], "Clay")
        self.assertEqual(len(w["games"]), 10)                         # the surface's matches only

    def test_needs_our_ids_and_the_prizepicks_formula(self):
        from src.books import feed
        self.assertIsNone(feed._tennis_windows("X", "aces", 4.5, {}))                     # no pricer id
        self.assertIsNone(feed._tennis_windows("X", "tennis_fantasy:underdog", 20.5,
                                               {"player_id": "1", "surface": "Hard"}))   # another app's formula
