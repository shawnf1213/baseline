"""FREEZE_LOG 120: PrizePicks goblins and demons priced on the Board, labelled,
and kept out of everything the Discord bot posts.

Run: cd backend && python -m unittest tests.test_goblins_demons
"""
import asyncio
import copy
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import board_pricer as BPR, live_board as LB  # noqa: E402
from src.books import feed as F, specials as SP  # noqa: E402
from src.books.aggregate import group  # noqa: E402
from src.books.schema import Offer  # noqa: E402


def _pp_board():
    """A PrizePicks tennis board: standard, goblin and demon lines."""
    inc = [{"type": "league", "id": "5", "attributes": {"name": "TENNIS"}},
           {"type": "new_player", "id": "p1", "attributes": {"name": "Dane Sweeny", "display_name": "Dane Sweeny"}},
           {"type": "new_player", "id": "p2", "attributes": {"name": "Rafael Jodar", "display_name": "Rafael Jodar"}}]

    def proj(i, pid, stat, line, ot, opp):
        return {"type": "projection", "id": str(i),
                "attributes": {"stat_type": stat, "line_score": line, "odds_type": ot, "description": opp,
                               "start_time": "2026-11-27T19:30:00-05:00", "status": "pre_game"},
                "relationships": {"league": {"data": {"type": "league", "id": "5"}},
                                  "new_player": {"data": {"type": "new_player", "id": pid}}}}
    data = [proj(1, "p1", "Fantasy Score", 17.0, "standard", "Christian Langmo"),
            proj(2, "p1", "Fantasy Score", 5.0, "goblin", "Christian Langmo"),
            proj(3, "p1", "Fantasy Score", 20.5, "demon", "Christian Langmo"),
            proj(4, "p1", "Break Points Won", 2.5, "goblin", "Christian Langmo"),
            proj(5, "p2", "Break Points Won", 3.5, "demon", "Cameron Norrie"),
            proj(6, "p2", "Aces", 6.5, "standard", "Cameron Norrie")]
    return {"data": data, "included": inc}


class LiveBoardSpecials(unittest.TestCase):

    def test_standard_rows_exactly_as_before(self):
        rows = LB._prizepicks_rows(_pp_board())
        self.assertEqual([(r["player"], r["prop_type"], r["line"], r["odds_type"]) for r in rows],
                         [("Dane Sweeny", "Fantasy Score", 17.0, "standard"),
                          ("Rafael Jodar", "Aces", 6.5, "standard")])

    def test_specials_are_their_own_list(self):
        sp = LB._prizepicks_rows(_pp_board(), odds_types=LB.SPECIAL_KINDS)
        self.assertEqual(sorted((r["player"], r["prop_type"], r["line"], r["odds_type"]) for r in sp),
                         [("Dane Sweeny", "Break Points Won", 2.5, "goblin"),
                          ("Dane Sweeny", "Fantasy Score", 5.0, "goblin"),
                          ("Dane Sweeny", "Fantasy Score", 20.5, "demon"),
                          ("Rafael Jodar", "Break Points Won", 3.5, "demon")])

    def test_one_request_serves_both(self):
        LB._cache.clear()
        with mock.patch.object(LB, "_prizepicks_fetch", return_value=_pp_board()) as f, \
             mock.patch.object(LB, "_slate_maps", return_value={"full": {}, "last": {}, "date": None}):
            b = LB.live_board("prizepicks")
            s = LB.live_specials("prizepicks")
        self.assertEqual(f.call_count, 1)
        self.assertEqual(b["count"], 2)
        self.assertTrue(all(r["odds_type"] == "standard" for r in b["rows"]))
        self.assertEqual(s["count"], 4)
        LB._cache.clear()


class PricerSpecials(unittest.TestCase):
    """The goblin/demon pass prices through the same endpoint function, never as
    a priced play, never into the standard table."""

    def setUp(self):
        self.calls = []
        calls = self.calls

        class PropRequest:
            def __init__(self, **kw):
                self.__dict__.update(kw)

        async def prop_calculate(req, request):
            calls.append(req)
            return {"model_projection": 3.9, "lean": "OVER", "confidence": 74, "bp_p_over": 0.71}

        self.fake_main = types.ModuleType("main")
        self.fake_main.PropRequest = PropRequest
        self.fake_main.prop_calculate = prop_calculate

        async def resolve(name, tour_hint, tours=None):
            return {"id": "1" if "Sweeny" in name else "2", "tour": "ATP", "rank": 150}

        async def context(pid, tour):
            return None
        self.patches = [mock.patch.dict(sys.modules, {"main": self.fake_main}),
                        mock.patch.object(BPR, "_resolve", resolve), mock.patch.object(BPR, "_context", context)]
        for p in self.patches:
            p.start()
        self.saved = (dict(BPR._priced), dict(BPR._priced_sp))
        BPR._priced.clear()
        BPR._priced_sp.clear()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        BPR._priced.clear()
        BPR._priced.update(self.saved[0])
        BPR._priced_sp.clear()
        BPR._priced_sp.update(self.saved[1])

    def _row(self, ot="goblin", line=2.5):
        return {"player": "Dane Sweeny", "opponent": "Christian Langmo", "prop_type": "Break Points Won",
                "line": line, "odds_type": ot, "tour": "ATP", "surface": "Hard", "tournament": "Somewhere"}

    def test_goblin_never_a_priced_play(self):
        r = self._row()
        rec = asyncio.run(BPR.price_row(r, record=False, into=BPR._priced_sp, key=BPR.special_key(r)))
        self.assertEqual(rec["status"], "priced")
        self.assertFalse(self.calls[0].priced_play)
        self.assertEqual(self.calls[0].prop_line, 2.5)
        self.assertEqual(rec["p_over"], 0.71)
        self.assertEqual(rec["odds_type"], "goblin")
        self.assertIn(BPR.special_key(r), BPR._priced_sp)
        self.assertEqual(BPR._priced, {})                       # the standard table untouched

    def test_standard_row_exactly_as_before(self):
        r = self._row(ot="standard", line=3.5)
        rec = asyncio.run(BPR.price_row(r))
        self.assertTrue(self.calls[0].priced_play)
        self.assertNotIn("p_over", rec)
        self.assertNotIn("odds_type", rec)
        self.assertIn(BPR.key_of(r), BPR._priced)
        self.assertEqual(BPR._priced_sp, {})

    def test_merge_specials(self):
        r = self._row()
        asyncio.run(BPR.price_row(r, record=False, into=BPR._priced_sp, key=BPR.special_key(r)))
        m = BPR.merge_specials([dict(r)])[0]
        self.assertEqual((m["pricing"], m["projection"], m["lean"], m["p_over"]), ("priced", 3.9, "OVER", 0.71))
        # a demon at another line is its own row, unpriced
        m2 = BPR.merge_specials([self._row(ot="demon", line=5.5)])[0]
        self.assertEqual(m2["pricing"], "pending")


def _offers(pp_lines, others=()):
    """PrizePicks rows [(line, kind)] plus other books' main lines [(book, line, over, under)]."""
    common = dict(sport="nhl", market="shots", player="Cole Caufield", team="MTL", opponent="BOS",
                  start="2026-11-28T00:00:00Z")
    out = [Offer(book="prizepicks", line=ln, kind=k, **common) for ln, k in pp_lines]
    out += [Offer(book=b, line=ln, over=o, under=u, kind="main", **common) for b, ln, o, u in others]
    return out


class Specials(unittest.TestCase):

    def setUp(self):
        SP.clear()

    def test_lines_and_card_line(self):
        g = group(_offers([(2.5, "goblin"), (4.5, "demon"), (5.5, "demon"), (1.5, "goblin")]))[0]
        self.assertIsNone(g["line"])                             # the "—" card
        self.assertEqual([(x["line"], x["kind"]) for x in SP.lines(g)],
                         [(1.5, "goblin"), (2.5, "goblin"), (4.5, "demon"), (5.5, "demon")])
        self.assertEqual(SP.card_line(g), {"book": "prizepicks", "line": 2.5, "kind": "goblin"})
        g2 = group(_offers([(4.5, "demon"), (5.5, "demon")]))[0]
        self.assertEqual(SP.card_line(g2)["line"], 4.5)
        g3 = group(_offers([(3.5, "standard"), (2.5, "goblin")]))[0]
        self.assertIsNone(SP.card_line(g3))                     # a main line exists: the card is unchanged

    def test_as_card_never_touches_the_cached_group(self):
        g = group(_offers([(4.5, "demon")]))[0]
        before = copy.deepcopy(g)
        c = SP.as_card(dict(g), SP.card_line(g))
        self.assertEqual(g, before)
        self.assertEqual((c["line"], c["kind"], c["over_only"]), (4.5, "demon", True))
        self.assertEqual(c["market_label"], "Shots on Goal · 😈 Demon")
        self.assertEqual(c["market_label_base"], "Shots on Goal")
        self.assertEqual((c["books"]["prizepicks"]["line"], c["books"]["prizepicks"]["kind"]), (4.5, "demon"))

    def test_present_over_only(self):
        # the chance is the model's own P(over) at the line, not its confidence
        o = SP.present({"projection": 3.9, "lean": "OVER", "confidence": 74, "p_over": 0.78}, 2.5, "goblin")
        self.assertEqual((o["lean"], o["confidence"], o["edge"], o["over_chance"]), ("OVER", 78.0, 1.4, 0.78))
        # the model's side is the under: no lean, no confidence, no edge on the card
        u = SP.present({"projection": 2.6, "lean": "UNDER", "confidence": 71, "p_over": 0.25}, 4.5, "demon")
        self.assertEqual((u["lean"], u["confidence"], u["edge"]), (None, None, None))
        self.assertEqual((u["model_lean"], u["model_confidence"], u["over_chance"]), ("UNDER", 71.0, 0.25))
        self.assertEqual(u["projection"], 2.6)
        # 11/27: the NBA's calibrated confidence on a far demon (62 under) is not the
        # chance; the raw P(over) 0.0597 is
        far = SP.present({"projection": 6.26, "lean": "UNDER", "confidence": 62, "p_over": 0.0597}, 13.5, "demon")
        self.assertEqual(far["over_chance"], 0.0597)
        # no P(over) from the model: its confidence, read on the lean side
        n = SP.present({"projection": 2.6, "lean": "UNDER", "confidence": 71}, 4.5, "demon")
        self.assertEqual(n["over_chance"], 0.29)
        # a lean the model's own P(over) contradicts is not shown as OVER
        c = SP.present({"projection": 13.0, "lean": "OVER", "confidence": 55, "p_over": 0.45}, 12.5, "demon")
        self.assertIsNone(c["lean"])
        self.assertIsNone(SP.present({}, 4.5, "demon"))

    def test_price_tennis_reads_the_pricer(self):
        g = {"sport": "tennis", "player": "Dane Sweeny", "player_key": "dane sweeny", "market": "bp_won"}
        table = {("dane sweeny", "bp_won", 2.5, "goblin"): {"projection": 3.9, "lean": "OVER", "confidence": 74,
                                                             "p_over": 0.71, "player_id": "1"}}
        with mock.patch.object(SP, "_tennis_table", return_value=table):
            got = SP.price("tennis", g, [{"book": "prizepicks", "line": 2.5, "kind": "goblin"},
                                         {"book": "prizepicks", "line": 4.5, "kind": "demon"}])
        self.assertEqual(got[(2.5, "goblin")]["projection"], 3.9)
        self.assertEqual(got[(2.5, "goblin")]["player_id"], "1")
        self.assertIsNone(got[(4.5, "demon")])                 # not priced yet

    def test_price_new_sport_at_the_goblin_line(self):
        g = group(_offers([(4.5, "demon"), (2.5, "goblin")]))[0]
        seen = []

        def price_board(sport, rows, budget_s=25.0):
            seen.append((sport, [(r["player_key"], r["market"], r["line"]) for r in rows]))
            r = rows[0]
            over = r["line"] < 3.1
            return {(r["player_key"], r["market"]): {"projection": 3.1, "lean": "OVER" if over else "UNDER",
                                                     "confidence": 66, "p_over": 0.66 if over else 0.34, "line": r["line"]}}
        with mock.patch("src.sportmodels.price_board", price_board):
            got = SP.price("nhl", g, SP.lines(g))
        self.assertEqual(seen, [("nhl", [("cole caufield", "shots", 2.5)]), ("nhl", [("cole caufield", "shots", 4.5)])])
        self.assertEqual(got[(2.5, "goblin")]["lean"], "OVER")
        self.assertIsNone(got[(4.5, "demon")]["lean"])
        self.assertAlmostEqual(got[(4.5, "demon")]["over_chance"], 0.34)

    def test_priced_lines_for_the_prop_page(self):
        g = group(_offers([(3.5, "standard"), (2.5, "goblin"), (4.5, "demon")]))[0]
        with mock.patch.object(SP, "price", return_value={(2.5, "goblin"): {"projection": 3.0}, (4.5, "demon"): None}):
            got = SP.priced_lines("nhl", g)
        self.assertEqual([(x["line"], x["kind"], x["label"]) for x in got],
                         [(2.5, "goblin", "👺 Goblin"), (4.5, "demon", "😈 Demon")])


class ClassicWorker(unittest.TestCase):
    """NBA / NFL lines are priced by the background worker, never in the request."""

    def setUp(self):
        SP.clear()

    def test_request_never_runs_the_model(self):
        import threading
        gate, calls = threading.Event(), []

        def slow(player, prop, line, team):
            calls.append((player, prop, line, team))
            gate.wait(5)
            return {"projection": 9.1, "lean": "OVER", "confidence": 61, "p_over": 0.6}
        g = {"sport": "nba", "player": "Kel'el Ware", "player_key": "kelel ware", "market": "rebounds", "team": "MIA"}
        items = [{"book": "prizepicks", "line": 7.5, "kind": "goblin"}]
        with mock.patch.object(SP, "_nba_price", slow):
            first = SP.price("nba", g, items)                 # queued: answers at once, unpriced
            self.assertIsNone(first[(7.5, "goblin")])
            gate.set()
            got = SP.priced_lines("nba", dict(g, books={"prizepicks": {"alts": [{"line": 7.5, "kind": "goblin"}]}}),
                                  wait_s=5.0)
        self.assertEqual(calls, [("Kel'el Ware", "reb", 7.5, "MIA")])          # once, by the worker
        self.assertEqual(got[0]["ours"]["projection"], 9.1)
        self.assertEqual(got[0]["ours"]["lean"], "OVER")


class FeedCards(unittest.TestCase):

    def setUp(self):
        F._memo.clear()
        SP.clear()

    def test_dash_card_becomes_the_priced_goblin(self):
        g = group(_offers([(2.5, "goblin"), (4.5, "demon")]))[0]
        before = copy.deepcopy(g)
        ours = SP.present({"projection": 3.1, "lean": "OVER", "confidence": 66}, 2.5, "goblin")
        with mock.patch.object(SP, "price", return_value={(2.5, "goblin"): ours}) as pr, \
             mock.patch.object(F, "windows", return_value=None) as w:
            c = F.cards("nhl", [g], mine={})[0]
        self.assertEqual(pr.call_args[0][2], [{"book": "prizepicks", "line": 2.5, "kind": "goblin"}])
        self.assertEqual((c["line"], c["kind"], c["over_only"]), (2.5, "goblin", True))
        self.assertEqual(c["market_label"], "Shots on Goal · 👺 Goblin")
        self.assertIs(c["ours"], ours)
        self.assertEqual(w.call_args[0][3], 2.5)                # the hit windows at the goblin line
        self.assertEqual(g, before)                              # the cached group is untouched

    def test_standard_cards_unchanged(self):
        offers = _offers([(3.5, "standard"), (2.5, "goblin")], others=[("draftkings", 3.5, -120, 100)])
        g = group(offers)[0]
        mine = {("cole caufield", "shots"): {"projection": 3.2, "line": 3.5, "lean": "UNDER", "confidence": 61}}
        with mock.patch.object(SP, "price") as pr, mock.patch.object(F, "windows", return_value=None):
            c = F.cards("nhl", [g], mine=mine)[0]
        pr.assert_not_called()
        self.assertEqual(c, dict(g, ours=mine[("cole caufield", "shots")], hits=None))


if __name__ == "__main__":
    unittest.main()
