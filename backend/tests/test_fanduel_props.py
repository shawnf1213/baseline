"""Tests for src/fanduel_props.py — FanDuel's line and prices on our props
(2026-11-03), and the guard that book_odds.match_markets (the FanDuel plays
feature, FREEZE_LOG 81) is unchanged by it.

    cd backend && python -m unittest tests.test_fanduel_props -v

Offline. The fixtures under tests/fixtures/fanduel/ are REAL sbapi responses
captured 2026-11-03 ~23:30 ET (NBA CHI @ NYK, NFL JAX @ BAL, ATP Paris Michelsen
v Alcaraz), trimmed: `attachments` only (no `layout`), runner price history and
headshot URLs dropped, and a subset of markets/events kept that covers every
parsing path plus markets that must be excluded. Prices are untouched.
tennis_match_markets_golden.json is match_markets' output on the tennis fixture
from the code as it stood before this module existed.
"""
import copy
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from src import fanduel_props as fdp  # noqa: E402
from src.api import book_odds  # noqa: E402

# The failure paths log warnings by design; keep them out of the test output.
__import__("logging").getLogger("baseline.fanduel_props").setLevel(__import__("logging").ERROR)

FX = os.path.join(HERE, "fixtures", "fanduel")
NOW = 1793763000.0          # 2026-11-04T03:30:00Z = 22:30 ET on 11/03, before every fixture event
NBA_EVENT = 36266776        # Chicago Bulls @ New York Knicks, 2026-11-05T00:40Z
NFL_EVENT = 36244870        # Jacksonville Jaguars @ Baltimore Ravens, 2026-11-06T01:16Z
TEN_EVENT = 36277500        # Alex Michelsen v Carlos Alcaraz, 2026-11-04T18:00Z
NBA_TABS = ("player-points", "player-rebounds", "player-assists", "player-threes", "player-combos")


def fx(name):
    with open(os.path.join(FX, name), encoding="utf-8") as f:
        return json.load(f)


def market(payload, mtype, name=None):
    for m in payload["attachments"]["markets"].values():
        if m["marketType"] == mtype and (name is None or m["marketName"] == name):
            return m
    raise KeyError(mtype)


def one_market_payload(payload, m):
    out = copy.deepcopy(payload)
    out["attachments"]["markets"] = {str(m["marketId"]): m}
    return out


def by(rows, **kw):
    return [r for r in rows if all(r.get(k) == v for k, v in kw.items())]


class FakeFanDuel:
    """Answers _fetch_json from the fixtures; records every path asked for."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, path):
        self.calls.append(path)
        for prefix, name in self.routes.items():
            if path.startswith(prefix):
                return (fx(name), 200) if name else (None, 404)
        return None, 404


def nba_routes():
    r = {"content-managed-page?page=SPORT&eventTypeId=7522": "nba_listing.json"}
    for t in NBA_TABS:
        r[f"event-page?eventId={NBA_EVENT}&tab={t}"] = f"nba_event_{t}.json"
    return r


def reset():
    fdp._listing_cache.clear()
    fdp._tab_cache.clear()
    fdp._tab_fail.clear()
    fdp._status.clear()
    fdp._breaker.update(until=0.0, backoff=fdp.BACKOFF_START, trips=0, last_status=None)


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


class Base(unittest.TestCase):
    def setUp(self):
        reset()
        self.clock = Clock(NOW)
        p = mock.patch("time.time", side_effect=self.clock)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(reset)

    def serve(self, routes):
        fake = FakeFanDuel(routes)
        p = mock.patch.object(fdp, "_fetch_json", side_effect=fake)
        p.start()
        self.addCleanup(p.stop)
        return fake


# ── listings ─────────────────────────────────────────────────────────────────
class ListingTests(unittest.TestCase):
    def test_nba_keeps_only_nba_fixtures(self):
        ev = fdp.parse_listing("nba", fx("nba_listing.json"))
        self.assertEqual([e["event_id"] for e in ev], [36266776, 36266773, 36266774, 36266772])
        names = {e["event_name"] for e in ev}
        # eBasketball and college games are "@" fixtures too; futures are not fixtures.
        self.assertNotIn("Los Angeles Lakers (OREZ) @ New York Knicks (UNDERRATED)", names)
        self.assertNotIn("CSU Fullerton @ San Diego State", names)
        self.assertEqual(ev[0]["sides"], ("Chicago Bulls", "New York Knicks"))
        self.assertEqual(ev[0]["start_ts"], 1793839200)          # 2026-11-05T00:40Z

    def test_nfl_keeps_only_nfl_games(self):
        ev = fdp.parse_listing("nfl", fx("nfl_listing.json"))
        self.assertEqual([e["event_id"] for e in ev], [36244870, 36244871, 36244880, 36275757])
        self.assertTrue(all(e["competition"] == "NFL" for e in ev))

    def test_tennis_drops_doubles_and_outrights(self):
        ev = fdp.parse_listing("tennis", fx("tennis_board.json"))
        self.assertEqual([e["event_name"] for e in ev],
                         ["Han Shi v Sakura Hosogi", "Leylah Fernandez v Sofia Kenin",
                          "Alex Michelsen v Carlos Alcaraz"])

    def test_window_and_date_selection(self):
        ev = fdp.parse_listing("nfl", fx("nfl_listing.json"))
        win = fdp._select("nfl", ev, None, now=NOW)            # 7 days: TNF, Sunday, MNF
        self.assertEqual([e["event_id"] for e in win], [36244870, 36244871, 36244880])
        self.assertEqual([e["event_id"] for e in fdp._select("nfl", ev, "2026-11-05", now=NOW)],
                         [36244870])                            # 01:16Z on the 6th is 20:16 ET on the 5th
        self.assertEqual(fdp._select("nfl", ev, "2026-11-04", now=NOW), [])
        later = NOW + 4 * 86400                                 # TNF has kicked off
        self.assertNotIn(36244870, [e["event_id"] for e in fdp._select("nfl", ev, None, now=later)])


# ── NBA ──────────────────────────────────────────────────────────────────────
class NBAParseTests(unittest.TestCase):
    def setUp(self):
        self.rows = fdp.parse_event("nba", fx("nba_event_player-points.json"), fetched_at=123)

    def test_two_way_points_line(self):
        r = by(self.rows, player="Jalen Brunson", prop="pts", market="main")
        self.assertEqual(len(r), 1)
        r = r[0]
        self.assertEqual((r["line"], r["over_american"], r["under_american"]), (24.5, -104, -128))
        self.assertEqual((r["over_decimal"], r["under_decimal"]), (1.9615, 1.7812))
        self.assertEqual((r["team"], r["opponent"]), ("NYK", "CHI"))
        self.assertFalse(r["one_sided"])
        self.assertEqual(r["sides"], "both")
        self.assertEqual((r["event_id"], r["start_ts"], r["fetched_at"]), (NBA_EVENT, 1793839200, 123))
        self.assertEqual(r["market_type"], "PLAYER_A_TOTAL_POINTS")
        t = by(self.rows, player="Tre Jones", prop="pts")[0]
        self.assertEqual((t["line"], t["over_american"], t["team"], t["opponent"]), (9.5, 104, "CHI", "NYK"))

    def test_ladder_rung_is_one_sided_over(self):
        r = by(self.rows, player="Jalen Brunson", prop="pts", market="ladder")
        self.assertEqual(sorted(x["line"] for x in r), [24.5, 39.5])   # 25+ and 40+
        rung = by(r, line=24.5)[0]
        self.assertEqual((rung["over_american"], rung["under_american"]), (-102, None))
        self.assertIsNone(rung["under_decimal"])
        self.assertTrue(rung["one_sided"])
        self.assertEqual(rung["sides"], "over")

    def test_quarter_and_game_markets_are_not_props(self):
        types = {r["market_type"] for r in self.rows}
        self.assertNotIn("PLAYER_A_1ST_QUARTER_POINTS", types)
        self.assertNotIn("1ST_QUARTER_-_TO_SCORE_10+_POINTS", types)
        self.assertNotIn("MONEY_LINE", types)
        self.assertNotIn("TOTAL_POINTS_(OVER/UNDER)", types)
        self.assertEqual(by(self.rows, player="Jalen Brunson", line=6.5), [])

    def test_every_nba_tab(self):
        reb = fdp.parse_event("nba", fx("nba_event_player-rebounds.json"))
        self.assertEqual(by(reb, player="Karl-Anthony Towns", prop="reb", market="main")[0]["line"], 12.5)
        self.assertEqual(sorted(r["line"] for r in by(reb, player="Jalen Smith", prop="reb")), [7.5, 9.5])
        ast = fdp.parse_event("nba", fx("nba_event_player-assists.json"))
        self.assertEqual(by(ast, player="Jalen Brunson", prop="ast", market="main")[0]["line"], 6.5)
        thr = fdp.parse_event("nba", fx("nba_event_player-threes.json"))
        hart = by(thr, player="Josh Hart", prop="fg3m", market="main")[0]
        self.assertEqual((hart["line"], hart["over_american"], hart["under_american"]), (1.5, -102, -130))
        self.assertEqual(by(thr, player="Jalen Brunson", prop="fg3m", line=0.5)[0]["over_american"], -1600)
        cmb = fdp.parse_event("nba", fx("nba_event_player-combos.json"))
        got = {r["prop"]: r["line"] for r in by(cmb, player="Jalen Brunson", market="main")}
        self.assertEqual(got, {"pra": 34.5, "pr": 27.5, "pa": 30.5, "ra": 9.5})
        self.assertEqual(by(cmb, player="Karl-Anthony Towns", prop="pra", market="ladder")[0]["line"], 24.5)
        self.assertEqual(by(cmb, player="Josh Giddey", prop="ra")[0]["line"], 14.5)
        self.assertNotIn("TO_RECORD_A_DOUBLE_DOUBLE", {r["market_type"] for r in cmb})


# ── NFL ──────────────────────────────────────────────────────────────────────
class NFLParseTests(unittest.TestCase):
    def setUp(self):
        self.rows = fdp.parse_event("nfl", fx("nfl_event_popular.json"))

    def test_the_four_props(self):
        mains = {(r["player"], r["prop"]): r for r in self.rows if r["market"] == "main"}
        self.assertEqual(mains[("Justice Hill", "receptions")]["over_american"], 110)
        self.assertEqual(mains[("Justice Hill", "receptions")]["under_american"], -146)
        self.assertEqual(mains[("Mark Andrews", "receiving_yards")]["line"], 18.5)
        self.assertEqual(mains[("Derrick Henry", "rush_yards")]["line"], 69.5)
        self.assertEqual(mains[("Trevor Lawrence", "pass_yards")]["line"], 237.5)
        self.assertEqual(mains[("Joe Fagnano", "pass_yards")]["line"], 160.5)

    def test_team_from_the_logo_slug(self):
        andrews = by(self.rows, player="Mark Andrews", prop="receiving_yards")[0]
        self.assertEqual((andrews["team"], andrews["opponent"]), ("BAL", "JAX"))
        tl = by(self.rows, player="Trevor Lawrence", prop="pass_yards", market="main")[0]
        self.assertEqual((tl["team"], tl["opponent"]), ("JAX", "BAL"))

    def test_alt_ladders(self):
        rec = by(self.rows, player="Mark Andrews", prop="receptions", market="ladder")
        self.assertEqual(sorted((r["line"], r["over_american"]) for r in rec)[:3],
                         [(1.5, -380), (2.5, -130), (3.5, 182)])
        self.assertTrue(all(r["one_sided"] and r["under_american"] is None for r in rec))
        self.assertEqual(by(self.rows, player="Derrick Henry", prop="rush_yards", line=39.5)[0]
                         ["over_american"], -700)
        self.assertEqual(by(self.rows, player="Trevor Lawrence", prop="pass_yards", line=149.5)[0]
                         ["over_american"], -1450)

    def test_markets_we_do_not_price(self):
        types = {r["market_type"] for r in self.rows}
        for t in ("PLAYER_X_PASSING_TOUCHDOWNS_HIGH", "ANY_TIME_TOUCHDOWN_SCORER", "MONEY_LINE"):
            self.assertNotIn(t, types)
        self.assertEqual(fdp.parse_event("nfl", fx("nfl_event_rushing-props.json")), [])

    def test_suffix_in_the_name_key(self):
        bt = by(self.rows, player="Brian Thomas Jr.", prop="receptions")[0]
        self.assertEqual(bt["player_key"], "brian thomas")


# ── tennis ───────────────────────────────────────────────────────────────────
class TennisParseTests(unittest.TestCase):
    def setUp(self):
        self.payload = fx("tennis_event_popular.json")
        self.rows = fdp.parse_event("tennis", self.payload)

    def test_total_games_under_both_players(self):
        tg = by(self.rows, prop="Total Games", market="main")
        self.assertEqual(sorted((r["player"], r["opponent"]) for r in tg),
                         [("Alex Michelsen", "Carlos Alcaraz"), ("Carlos Alcaraz", "Alex Michelsen")])
        for r in tg:
            self.assertEqual((r["line"], r["over_american"], r["under_american"]), (21.5, -108, -126))
            self.assertEqual(r["scope"], "match")
            self.assertIsNone(r["team"])

    def test_alternative_total_games_rungs(self):
        alt = by(self.rows, prop="Total Games", market="alt", player="Carlos Alcaraz")
        self.assertGreater(len(alt), 10)
        lone = by(alt, line=14.5)[0]                    # "Under 14.5" has no Over beside it
        self.assertEqual((lone["sides"], lone["over_american"], lone["under_american"]),
                         ("under", None, 3000))
        both = [r for r in alt if r["sides"] == "both"]
        self.assertTrue(both and all(r["over_american"] and r["under_american"] for r in both))

    def test_ace_ladders(self):
        mic = {r["line"]: r for r in by(self.rows, prop="Aces", player="Alex Michelsen")}
        self.assertEqual(sorted(mic), [0.5, 2.5, 4.5, 6.5])
        # "Zero" is the under of 0.5 and pairs with "1+": a real two-way rung.
        self.assertEqual((mic[0.5]["over_american"], mic[0.5]["under_american"]), (-700, 440))
        self.assertFalse(mic[0.5]["one_sided"])
        self.assertEqual((mic[2.5]["over_american"], mic[2.5]["under_american"]), (105, None))
        self.assertTrue(mic[2.5]["one_sided"])
        self.assertEqual(mic[2.5]["opponent"], "Carlos Alcaraz")
        alc = {r["line"]: r["over_american"] for r in by(self.rows, prop="Aces", player="Carlos Alcaraz")}
        self.assertEqual(alc, {2.5: -700, 4.5: -170, 6.5: 185, 8.5: 500, 10.5: 1600})
        self.assertTrue(all(r["market"] == "ladder" for r in by(self.rows, prop="Aces")))

    def test_match_level_and_set_markets_are_not_props(self):
        types = {r["market_type"] for r in self.rows}
        self.assertEqual(types, {"MATCH_TOTAL_GAMES", "ALTERNATIVE_MATCH_TOTAL_GAMES",
                                 "PLAYER_A_ACES", "PLAYER_B_ACES"})
        self.assertEqual(by(self.rows, prop="Double Faults"), [])

    def test_double_faults_if_fanduel_ever_lists_them(self):
        # FanDuel's catalogue has no double-fault market; the parser takes one
        # in either shape. Built from the real ace market, renamed.
        m = copy.deepcopy(market(self.payload, "PLAYER_A_ACES"))
        m.update(marketType="PLAYER_A_DOUBLE_FAULTS", marketName="Alex Michelsen Double Faults")
        rows = fdp.parse_event("tennis", one_market_payload(self.payload, m))
        self.assertEqual({r["prop"] for r in rows}, {"Double Faults"})
        self.assertEqual(rows[0]["player"], "Alex Michelsen")
        m2 = copy.deepcopy(m)
        m2["runners"] = copy.deepcopy(market(self.payload, "MATCH_TOTAL_GAMES")["runners"])
        for r, nm in zip(m2["runners"], ("Over 3.5", "Under 3.5")):
            r["runnerName"] = nm
        rows = fdp.parse_event("tennis", one_market_payload(self.payload, m2))
        self.assertEqual([(r["line"], r["market"], r["sides"]) for r in rows], [(3.5, "main", "both")])


# ── one-sided, closed and in-play markets ────────────────────────────────────
class NeverInventTests(unittest.TestCase):
    def setUp(self):
        self.payload = fx("nba_event_player-points.json")
        self.m = copy.deepcopy(market(self.payload, "PLAYER_A_TOTAL_POINTS"))

    def rows(self, m=None, payload=None):
        return fdp.parse_event("nba", payload or one_market_payload(self.payload, m or self.m))

    def test_suspended_side_leaves_a_one_sided_row(self):
        for r in self.m["runners"]:
            if r["result"]["type"] == "UNDER":
                r["runnerStatus"] = "SUSPENDED"
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["line"], r["over_american"], r["under_american"], r["under_decimal"]),
                         (24.5, -104, None, None))
        self.assertTrue(r["one_sided"])
        self.assertEqual(r["sides"], "over")

    def test_no_priced_side_no_row(self):
        for r in self.m["runners"]:
            r["runnerStatus"] = "SUSPENDED"
        self.assertEqual(self.rows(), [])

    def test_closed_or_in_play_market(self):
        self.assertEqual(self.rows(dict(self.m, marketStatus="SUSPENDED")), [])
        self.assertEqual(self.rows(dict(self.m, inPlay=True)), [])
        p = one_market_payload(self.payload, self.m)
        for e in p["attachments"]["events"].values():
            e["inPlay"] = True
        self.assertEqual(self.rows(payload=p), [])

    def test_runners_on_two_lines_are_not_one_market(self):
        self.m["runners"][0]["handicap"] = 23.5
        self.assertEqual(self.rows(), [])

    def test_american_computed_when_fanduel_prints_none(self):
        for r in self.m["runners"]:
            r["winRunnerOdds"].pop("americanDisplayOdds", None)
        r = self.rows()[0]
        self.assertEqual((r["over_american"], r["under_american"]), (-104, -128))


# ── names and props ──────────────────────────────────────────────────────────
class NameAndPropTests(unittest.TestCase):
    def test_name_key(self):
        same = [("Nikola Jokić", "Nikola Jokic"), ("Brian Thomas Jr.", "Brian Thomas"),
                ("P.J. Washington", "PJ Washington"), ("Kevin Byard III", "Kevin Byard"),
                ("Karl-Anthony Towns", "Karl Anthony Towns"), ("Ja'Kobi Lane", "JaKobi Lane"),
                ("O.G. Anunoby", "OG Anunoby"), ("Jaren Jackson Jr", "JAREN JACKSON"),
                ("Tomás Martín Etcheverry", "Tomas Martin Etcheverry")]
        for a, b in same:
            self.assertEqual(fdp.norm_name(a), fdp.norm_name(b), (a, b))
        self.assertNotEqual(fdp.norm_name("Jalen Smith"), fdp.norm_name("Jabari Smith"))
        self.assertEqual(fdp.norm_name(None), "")

    def test_loose_match_needs_one_player(self):
        rows = [{"player_key": "jalen brunson"}, {"player_key": "jalen smith"},
                {"player_key": "jabari smith"}]
        self.assertEqual(fdp._candidates(rows, "J. Brunson"), [rows[0]])
        self.assertEqual(fdp._candidates(rows, "J. Smith"), [])        # two Smiths: refuse
        self.assertEqual(fdp._candidates(rows, "Brunson"), [])         # a surname alone: refuse

    def test_prop_spellings(self):
        cases = {("nba", "Points"): "pts", ("nba", "3-PT Made"): "fg3m",
                 ("nba", "3-Pointers Made"): "fg3m", ("nba", "Pts+Rebs+Asts"): "pra",
                 ("nba", "Pts + Rebs + Asts"): "pra", ("nba", "Rebs+Asts"): "ra",
                 ("nba", "pa"): "pa", ("nba", "Fantasy Score"): None,
                 ("nfl", "Rush Yards"): "rush_yards", ("nfl", "Passing Yards"): "pass_yards",
                 ("nfl", "receiving_yards"): "receiving_yards", ("nfl", "Receptions"): "receptions",
                 ("tennis", "Total Games"): "Total Games", ("tennis", "aces"): "Aces",
                 ("tennis", "Double Faults"): "Double Faults", ("tennis", "Games Played"): "Total Games",
                 ("tennis", "Break Points Won"): None, ("tennis", "Fantasy Score"): None}
        for (s, p), want in cases.items():
            self.assertEqual(fdp.canon_prop(s, p), want, (s, p))

    def test_prop_keys_mirror_the_engines(self):
        from nba import props as nba_props, lines as nba_lines
        from nfl import props as nfl_props, lines as nfl_lines
        self.assertEqual(set(fdp.PROPS["nba"]), set(nba_props.SUPPORTED) - {"nba_fantasy_pts"})
        self.assertEqual(set(fdp.PROPS["nfl"]), set(nfl_props.SUPPORTED))
        for label, key in list(nba_lines.PP_PROP_MAP.items()) + list(nba_lines.PROP_MAP.items()):
            if key in fdp.PROPS["nba"]:
                self.assertEqual(fdp.canon_prop("nba", label), key, label)
        for label, key in list(nfl_lines.PP_PROP_MAP.items()) + list(nfl_lines.PROP_MAP.items()):
            self.assertEqual(fdp.canon_prop("nfl", label), key, label)
        for key in nba_props.SUPPORTED:
            if key in fdp.PROPS["nba"]:
                self.assertEqual(fdp.canon_prop("nba", nba_props.PROP_LABEL[key]), key)


# ── props(): the sweep, the cache and failure ────────────────────────────────
class PropsTests(Base):
    def test_compact_and_alt_views(self):
        fake = self.serve(nba_routes())
        rows = fdp.props("nba")
        # three of the four listed games have no fixture: their reads fail, the
        # one that answers still serves.
        self.assertEqual({r["event_id"] for r in rows}, {NBA_EVENT})
        st = fdp.status("nba")
        self.assertEqual((st["events"], st["reads"], st["fetched"], st["failed"], st["missing"]),
                         (4, 20, 5, 15, 15))
        self.assertTrue(st["available"])
        self.assertEqual(by(rows, player="Jalen Brunson", prop="pts", market="ladder"), [])
        self.assertEqual(len(by(rows, player="Jalen Brunson", prop="pts")), 1)
        self.assertEqual(sorted(r["line"] for r in by(rows, player="Jalen Smith", prop="reb")),
                         [7.5, 9.5])                              # ladder-only player keeps his rungs
        full = fdp.props("nba", alt=True)
        self.assertEqual(len(by(full, player="Jalen Brunson", prop="pts")), 3)
        self.assertGreater(len(full), len(rows))
        st = fdp.status("nba")                     # nothing new fetched; still 15 reads short
        self.assertEqual((st["fetched"], st["failed"], st["cached"], st["waiting"], st["missing"]),
                         (0, 0, 5, 15, 15))
        n = len(fake.calls)
        fdp.props("nba", "2026-11-04")                           # 19:40 ET tip, same rows, all cached
        self.assertEqual(len(fake.calls), n)
        self.assertEqual(fake.calls[0], "content-managed-page?page=SPORT&eventTypeId=7522")
        self.assertEqual(sum(1 for c in fake.calls if c.startswith("event-page")), 20)

    def test_rows_sorted_and_copied(self):
        self.serve(nba_routes())
        rows = fdp.props("nba")
        self.assertEqual(rows, sorted(rows, key=fdp._sort_key))
        rows[0]["line"] = -1
        self.assertNotEqual(fdp.props("nba")[0]["line"], -1)

    def test_failed_read_is_not_retried_at_once(self):
        fake = self.serve(nba_routes())
        fdp.props("nba")
        n = len(fake.calls)
        self.clock.t += fdp.TTL + 1                             # fresh reads expire...
        fdp.props("nba")
        # ...5 good reads + the listing are re-fetched; the 15 failures wait RETRY_S.
        self.assertLessEqual(len(fake.calls) - n, 1 + 5 + 15)

    def test_stale_reads_are_served_then_dropped(self):
        self.serve(nba_routes())
        self.assertTrue(fdp.props("nba"))
        self.serve({})                                           # FanDuel goes dark
        self.clock.t += fdp.TTL + 5
        rows = fdp.props("nba")
        self.assertTrue(rows)                                    # last good read, under STALE_MAX
        self.assertEqual(fdp.oldest_fetch(rows), int(NOW))
        self.clock.t += fdp.STALE_MAX
        self.assertEqual(fdp.props("nba"), [])
        self.assertFalse(fdp.status("nba")["available"])

    def test_listing_failure_is_an_empty_answer(self):
        self.serve({})
        self.assertEqual(fdp.props("nfl"), [])
        st = fdp.status("nfl")
        self.assertFalse(st["available"])
        self.assertIn("listing unavailable", st["reason"])

    def test_bad_input_never_raises(self):
        self.serve(nba_routes())
        self.assertEqual(fdp.props("mlb"), [])
        self.assertEqual(fdp.props("nba", "11/04/2026"), [])
        self.assertIsNone(fdp.match("nba", "", "pts", 20.5))
        self.assertIsNone(fdp.match("nba", "Jalen Brunson", "Fantasy Score", 40.5))
        with mock.patch.object(fdp, "ENABLED", False):
            self.assertEqual(fdp.props("nba"), [])
        with mock.patch.object(fdp, "_listing", side_effect=RuntimeError("boom")):
            self.assertEqual(fdp.props("nba"), [])

    def test_nfl_and_tennis_sweeps(self):
        fake = self.serve({"content-managed-page?page=CUSTOM&customPageId=nfl": "nfl_listing.json",
                           f"event-page?eventId={NFL_EVENT}&tab=popular": "nfl_event_popular.json"})
        rows = fdp.props("nfl")
        self.assertEqual({r["event_id"] for r in rows}, {NFL_EVENT})
        self.assertEqual({c for c in fake.calls if c.startswith("event-page")},
                         {f"event-page?eventId={e}&tab=popular" for e in (36244870, 36244871, 36244880)})
        fake = self.serve({"content-managed-page?page=SPORT&eventTypeId=2": "tennis_board.json",
                           f"event-page?eventId={TEN_EVENT}&tab=popular": "tennis_event_popular.json"})
        rows = fdp.props("tennis")
        self.assertEqual({r["prop"] for r in rows}, {"Total Games", "Aces"})
        self.assertEqual(len(by(rows, prop="Total Games")), 2)   # main only, once per player
        self.assertEqual(len(by(rows, prop="Aces")), 9)          # ladder-only: every rung
        self.assertEqual(sum(1 for c in fake.calls if c.startswith("event-page")), 3)


# ── match(): FanDuel's row for one of our lines ──────────────────────────────
class MatchTests(Base):
    def setUp(self):
        super().setUp()
        routes = nba_routes()
        routes.update({
            "content-managed-page?page=CUSTOM&customPageId=nfl": "nfl_listing.json",
            f"event-page?eventId={NFL_EVENT}&tab=popular": "nfl_event_popular.json",
            "content-managed-page?page=SPORT&eventTypeId=2": "tennis_board.json",
            f"event-page?eventId={TEN_EVENT}&tab=popular": "tennis_event_popular.json"})
        self.serve(routes)

    def test_same_line(self):
        m = fdp.match("nba", "Jalen Brunson", "Points", 24.5)
        self.assertEqual((m["line"], m["over_american"], m["under_american"]), (24.5, -104, -128))
        self.assertTrue(m["line_equal"])
        self.assertEqual(m["line_diff"], 0.0)
        self.assertIsNone(m["exact_alt"])

    def test_different_line_returns_fanduels_main(self):
        m = fdp.match("nba", "Jalen Brunson", "pts", 23.5)
        self.assertEqual((m["line"], m["market"], m["line_equal"], m["line_diff"]), (24.5, "main", False, 1.0))
        self.assertIsNone(m["exact_alt"])
        m = fdp.match("nba", "Jalen Brunson", "pts", 39.5)
        self.assertEqual((m["line"], m["line_diff"]), (24.5, -15.0))
        self.assertEqual((m["exact_alt"]["line"], m["exact_alt"]["over_american"],
                          m["exact_alt"]["under_american"]), (39.5, 1700, None))

    def test_no_line_given(self):
        m = fdp.match("nba", "Karl-Anthony Towns", "Pts+Rebs+Asts")
        self.assertEqual((m["line"], m["market"]), (36.5, "main"))
        self.assertIsNone(m["line_equal"])

    def test_ladder_only_player(self):
        m = fdp.match("nba", "Jalen Smith", "Rebounds", 7.5)
        self.assertEqual((m["line"], m["market"], m["one_sided"], m["line_equal"]), (7.5, "ladder", True, True))
        m = fdp.match("nba", "Jalen Smith", "Rebounds", 8.5)                  # between the rungs
        self.assertIn(m["line"], (7.5, 9.5))
        self.assertFalse(m["line_equal"])

    def test_name_variants(self):
        m = fdp.match("nfl", "Brian Thomas", "Receptions", 1.5)
        self.assertEqual((m["player"], m["line_equal"]), ("Brian Thomas Jr.", True))
        self.assertEqual(fdp.match("nba", "J. Brunson", "Points", 24.5)["player"], "Jalen Brunson")
        self.assertIsNone(fdp.match("nba", "Brunson", "Points", 24.5))
        self.assertIsNone(fdp.match("nba", "Jalen Brunson", "Steals", 1.5))

    def test_nfl_ladder_and_main(self):
        m = fdp.match("nfl", "Mark Andrews", "receptions", 2.5)
        self.assertEqual((m["line"], m["over_american"], m["one_sided"], m["line_equal"]), (2.5, -130, True, True))
        m = fdp.match("nfl", "Derrick Henry", "Rush Yards", 64.5)
        self.assertEqual((m["line"], m["market"], m["line_diff"]), (69.5, "main", 5.0))
        self.assertIsNone(m["exact_alt"])
        m = fdp.match("nfl", "Derrick Henry", "Rush Yards", 59.5)
        self.assertEqual((m["line"], m["exact_alt"]["line"], m["exact_alt"]["over_american"]), (69.5, 59.5, -192))

    def test_tennis(self):
        m = fdp.match("tennis", "Carlos Alcaraz", "Total Games", 21.5, opponent="Alex Michelsen")
        self.assertEqual((m["line"], m["line_equal"], m["opponent"]), (21.5, True, "Alex Michelsen"))
        m = fdp.match("tennis", "Alex Michelsen", "Total Games", 22.5)
        self.assertEqual((m["line"], m["market"], m["line_equal"]), (21.5, "main", False))
        self.assertEqual((m["exact_alt"]["line"], m["exact_alt"]["market"]), (22.5, "alt"))
        m = fdp.match("tennis", "Carlos Alcaraz", "Aces", 6.5)
        self.assertEqual((m["line"], m["over_american"], m["one_sided"], m["line_equal"]), (6.5, 185, True, True))
        m = fdp.match("tennis", "Alex Michelsen", "Aces", 0.5)
        self.assertEqual((m["over_american"], m["under_american"]), (-700, 440))
        self.assertIsNone(fdp.match("tennis", "Carlos Alcaraz", "Double Faults", 2.5))
        self.assertIsNone(fdp.match("tennis", "Carlos Alcaraz", "Break Points Won", 3.5))

    def test_match_many_is_aligned(self):
        res = fdp.match_many("nba", [{"player": "Jalen Brunson", "prop": "pts", "line": 24.5},
                                     {"player": "Nobody Here", "prop": "pts", "line": 1.5},
                                     {"player": "Josh Hart", "prop": "3-PT Made", "line": 1.5}])
        self.assertEqual([r and r["line"] for r in res], [24.5, None, 1.5])

    def test_back_to_back_picks_the_right_game(self):
        p = fx("nba_event_player-points.json")
        a = dict(fdp.parse_listing("nba", fx("nba_listing.json"))[0])
        b = dict(a, event_id=999, start_ts=a["start_ts"] + 86400)
        p2 = copy.deepcopy(p)                   # the next night's game: same menu, new event id
        for m in p2["attachments"]["markets"].values():
            m["eventId"] = 999
        p2["attachments"]["events"] = {"999": dict(next(iter(p["attachments"]["events"].values())),
                                                   eventId=999)}
        rows = fdp.parse_event("nba", p, a) + fdp.parse_event("nba", p2, b)
        self.assertEqual({r["event_id"] for r in rows}, {a["event_id"], 999})
        # a market that names another event is never folded into this one
        self.assertEqual(fdp.parse_event("nba", p, b), [])
        cands = [r for r in rows if r["player"] == "Jalen Brunson" and r["prop"] == "pts"]
        self.assertEqual(fdp._pick(cands, 24.5, None)["event_id"], a["event_id"])        # soonest
        self.assertEqual(fdp._pick(cands, 24.5, b["start_ts"] - 600)["event_id"], 999)  # nearest


# ── traffic rules ────────────────────────────────────────────────────────────
class TrafficTests(unittest.TestCase):
    def setUp(self):
        reset()
        self.addCleanup(reset)

    def test_no_user_agent_override(self):
        self.assertNotIn("user-agent", {k.lower() for k in fdp._HEADERS})
        self.assertEqual(fdp.IMPERSONATE, "chrome124")

    @unittest.skipUnless(__import__("importlib").util.find_spec("curl_cffi"), "curl_cffi not installed")
    def test_fetch_is_direct_impersonated_and_bare(self):
        seen = {}

        class R:
            status_code = 200

            def json(self):
                return {"ok": 1}

        def fake_get(url, **kw):
            seen.update(kw, url=url)
            return R()

        with mock.patch("curl_cffi.requests.get", side_effect=fake_get), \
                mock.patch.object(fdp, "_pace"):
            data, st = fdp._fetch_json("event-page?eventId=1&tab=popular")
        self.assertEqual((data, st), ({"ok": 1}, 200))
        self.assertEqual(seen["impersonate"], "chrome124")
        self.assertNotIn("proxies", seen)
        self.assertNotIn("proxy", seen)
        self.assertNotIn("user-agent", {k.lower() for k in seen["headers"]})
        self.assertTrue(seen["url"].startswith(f"{fdp.BASE}/event-page?eventId=1&tab=popular&"))
        self.assertIn("_ak=", seen["url"])

    @unittest.skipUnless(__import__("importlib").util.find_spec("curl_cffi"), "curl_cffi not installed")
    def test_refusal_opens_the_breaker(self):
        calls = []

        class R:
            status_code = 429

        with mock.patch("curl_cffi.requests.get", side_effect=lambda url, **kw: calls.append(url) or R()), \
                mock.patch.object(fdp, "_pace"):
            self.assertEqual(fdp._fetch_json("a?x=1"), (None, 429))
            self.assertEqual(fdp._fetch_json("b?x=1"), (None, "backoff"))     # no request sent
        self.assertEqual(len(calls), 1)
        self.assertTrue(fdp.status()["breaker"]["open"])
        self.assertEqual(fdp._breaker["backoff"], fdp.BACKOFF_START * 2)


# ── the endpoint ─────────────────────────────────────────────────────────────
class EndpointTests(Base):
    @classmethod
    def setUpClass(cls):
        # The FastAPI app; no startup hook runs on import (test_nfl_priced's
        # pattern). main.py calls logging.basicConfig, so the root logger is
        # put back as it was.
        import logging
        import warnings
        root = logging.getLogger()
        handlers, level = list(root.handlers), root.level
        logging.disable(logging.INFO)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                import main  # noqa: E402
        finally:
            logging.disable(logging.NOTSET)
            root.handlers[:] = handlers
            root.setLevel(level)
        cls.main = main

    def call(self, **kw):
        import asyncio
        return asyncio.run(self.main.fanduel_props_get(**kw))

    def test_route_and_gate(self):
        from src import gate
        have = {(m, r.path) for r in self.main.app.routes for m in (getattr(r, "methods", None) or ())}
        self.assertIn(("GET", "/api/fanduel/props"), have)
        self.assertEqual(gate.classify("GET", "/api/fanduel/props"), "premium")

    def test_answer_shape(self):
        self.serve(nba_routes())
        out = self.call(sport="NBA", date="2026-11-04", alt=0)
        self.assertEqual(set(out) >= {"rows", "n", "fetched_at"}, True)
        self.assertEqual(out["n"], len(out["rows"]))
        self.assertGreater(out["n"], 0)
        self.assertEqual(out["fetched_at"], int(NOW))
        self.assertTrue(out["available"])
        self.assertFalse(out["refused"])
        self.assertEqual((out["sport"], out["date"], out["events"], out["missing_reads"]),
                         ("nba", "2026-11-04", 4, 15))
        json.dumps(out)                                          # serialisable as returned
        self.assertGreater(self.call(sport="nba", alt=1)["n"], out["n"])

    def test_unreachable_book(self):
        self.serve({})
        out = self.call(sport="tennis")
        self.assertEqual((out["rows"], out["n"], out["fetched_at"], out["available"]), ([], 0, None, False))

    def test_bad_requests(self):
        from fastapi import HTTPException
        for kw in ({"sport": "mlb"}, {"sport": "nba", "date": "tomorrow"}):
            with self.assertRaises(HTTPException) as cm:
                self.call(**kw)
            self.assertEqual(cm.exception.status_code, 400)


# ── book_odds.match_markets is unchanged ─────────────────────────────────────
class MatchMarketsUnchangedTests(unittest.TestCase):
    """The FanDuel plays feature (FREEZE_LOG 81) reads book_odds.match_markets.
    Its moneyline / To Win A Set / game spread output on the real tennis
    fixture must stay byte-identical, and this module must not touch its cache."""

    NOW = 1793793600.0      # 2026-11-04T12:00:00Z
    START = 1793815200      # 2026-11-04T18:00:00Z

    def run_match_markets(self):
        board = list(fx("tennis_board.json")["attachments"]["events"].values())
        event = fx("tennis_event_popular.json")
        out = {}
        with mock.patch.object(book_odds, "fetch_board", return_value=board), \
                mock.patch.object(book_odds, "_get", return_value=event), \
                mock.patch("time.time", return_value=self.NOW):
            for key, (p, o) in {"alcaraz": ("Carlos Alcaraz", "Alex Michelsen"),
                                "michelsen": ("Alex Michelsen", "Carlos Alcaraz")}.items():
                book_odds._cache.clear()
                out[key] = book_odds.match_markets(p, o, self.START)
        book_odds._cache.clear()
        return out

    def test_byte_identical_to_golden(self):
        golden = fx("tennis_match_markets_golden.json")
        self.assertEqual(json.dumps(self.run_match_markets(), sort_keys=True),
                         json.dumps(golden, sort_keys=True))
        self.assertTrue(golden["alcaraz"]["moneyline"] and golden["alcaraz"]["win_a_set"]
                        and golden["alcaraz"]["game_spread"])

    def test_a_props_sweep_leaves_book_odds_alone(self):
        reset()
        book_odds._cache.clear()
        fake = FakeFanDuel({"content-managed-page?page=SPORT&eventTypeId=2": "tennis_board.json",
                            f"event-page?eventId={TEN_EVENT}&tab=popular": "tennis_event_popular.json"})
        with mock.patch.object(fdp, "_fetch_json", side_effect=fake), \
                mock.patch("time.time", return_value=NOW):
            self.assertTrue(fdp.props("tennis", alt=True))
        self.assertEqual(book_odds._cache, {})
        reset()
        golden = fx("tennis_match_markets_golden.json")
        self.assertEqual(json.dumps(self.run_match_markets(), sort_keys=True),
                         json.dumps(golden, sort_keys=True))


if __name__ == "__main__":
    unittest.main()
