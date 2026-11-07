"""The NBA recap shows the slips that POSTED — not the whole list paired up
(operator 2026-11-07: "nba recaps posting slips that did not post only 2 slips
for nba post at this time"; FREEZE_LOG 89).

The board posts its LIST (up to 10 plays), then at most two slips from the top
four. Every play is logged; the list-only plays carry drivers.post_kind
"single" so slipview never pairs them. nba/store.py sliced the drivers JSON at
4,000 characters, and since the absences block joined it (10/29) the slice cut
nearly every row mid-document — the tag was there but unreadable, so the
11/4-11/7 recaps showed five "slips". These tests pin:
  * a cut document still reads as single when it carries the tag;
  * the 11/6 PrizePicks record rebuilds as ⭐ Slip + Slip 2 + six singles;
  * new drivers documents always parse, keep post_kind, and only shed blocks
    past the cap;
  * log_board writes parseable drivers with the tag first.

    cd backend && python -m unittest tests.test_nba_recap_singles -v

Nothing here touches the network or Postgres.
"""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import slipview as sv  # noqa: E402
from nba import store  # noqa: E402

T0 = "2026-11-06T16:01:06.120000+00:00"


def _cut(d: dict) -> str:
    """The old writer: json.dumps(...)[:4000]."""
    return json.dumps(d, default=str)[:4000]


def _old_drivers(post_kind=None) -> dict:
    """A drivers document shaped like the live 11/06 rows (key order as the old
    writer had it: post_kind after confidence_framework, absences last)."""
    return {"projection_mean": 7.1, "minutes": 28.4, "per_stat": {"x": "y" * 1300},
            "confidence_framework": 61.0, "post_kind": post_kind,
            "projection_by_version": {"v": "z" * 550},
            "absences": {"samples": ["a" * 40] * 200}}


def _row(i, player, star=0, post_kind=None, result="W"):
    return {"id": 480 + i, "player": player, "is_star": star, "result": result,
            "generated_at": T0, "drivers": _cut(_old_drivers(post_kind))}


# The 11/06 PrizePicks record as logged: four slip legs, then the list's six.
NOV6 = ([_row(0, "Neemias Queta", star=1), _row(1, "Shai Gilgeous-Alexander"),
         _row(2, "Keldon Johnson"), _row(3, "Jaylen Brown")]
        + [_row(4 + j, p, post_kind="single", result=res) for j, (p, res) in enumerate(
            [("Donovan Mitchell", "L"), ("Collin Murray-Boyles", "L"), ("VJ Edgecombe", "W"),
             ("Coby White", "W"), ("LaMelo Ball", "L"), ("P.J. Washington", "W")])])


class CutDocuments(unittest.TestCase):
    def test_old_rows_really_are_unparseable(self):
        for r in NOV6:
            self.assertEqual(len(r["drivers"]), 4000)
            with self.assertRaises(ValueError):
                json.loads(r["drivers"])

    def test_cut_document_with_the_tag_is_single(self):
        self.assertTrue(sv.is_single(NOV6[4]))

    def test_cut_document_without_the_tag_is_a_slip_leg(self):
        self.assertFalse(sv.is_single(NOV6[0]))

    def test_whole_documents_read_as_before(self):
        self.assertTrue(sv.is_single({"drivers": json.dumps({"post_kind": "single"})}))
        self.assertFalse(sv.is_single({"drivers": json.dumps({"post_kind": None})}))
        self.assertTrue(sv.is_single({"drivers": {"post_kind": "single"}}))
        self.assertTrue(sv.is_single({"pick_group": "single"}))
        self.assertFalse(sv.is_single({"drivers": None}))
        self.assertFalse(sv.is_single({"drivers": "null"}))

    def test_nov6_rebuilds_as_the_two_slips_that_posted(self):
        g = sv.groups(NOV6)
        self.assertEqual([lbl for lbl, _ in g], ["⭐ Slip", "Slip 2"])
        self.assertEqual([[r["player"] for r in legs] for _, legs in g],
                         [["Neemias Queta", "Shai Gilgeous-Alexander"],
                          ["Keldon Johnson", "Jaylen Brown"]])
        self.assertEqual([r["player"] for r in sv.singles(NOV6)],
                         ["Donovan Mitchell", "Collin Murray-Boyles", "VJ Edgecombe",
                          "Coby White", "LaMelo Ball", "P.J. Washington"])
        self.assertEqual(sv.record_line([sv.result(legs) for _, legs in g]),
                         "**Slips:** 2/2 cashed (100%)")


class DriversJson(unittest.TestCase):
    def test_normal_document_is_plain_json(self):
        d = {"post_kind": "single", "minutes": 30.0, "absences": {"applied": True}}
        self.assertEqual(store._drivers_json(dict(d)), json.dumps(d))

    def test_the_old_sizes_now_fit_whole(self):
        d = _old_drivers("single")
        s = store._drivers_json(dict(d))
        self.assertGreater(len(s), 4000)
        self.assertEqual(json.loads(s), json.loads(json.dumps(d)))

    def test_over_the_cap_sheds_the_bulkiest_block_first(self):
        d = {"post_kind": "single", "minutes": 30.0,
             "absences": {"samples": ["a" * 100] * 400}, "per_stat": {"p": 1}}
        s = store._drivers_json(dict(d))
        self.assertLessEqual(len(s), store.DRIVERS_MAX)
        out = json.loads(s)
        self.assertEqual(out["post_kind"], "single")
        self.assertEqual(out["_shed"], ["absences"])
        self.assertEqual(out["per_stat"], {"p": 1})

    def test_last_resort_keeps_the_scalars_and_parses(self):
        d = {"post_kind": "single", "minutes": 30.0, "rotation": "starter",
             "components": ["c" * 100] * 400}
        out = json.loads(store._drivers_json(dict(d)))
        self.assertTrue(out["_truncated"])
        self.assertEqual((out["post_kind"], out["minutes"], out["rotation"]),
                         ("single", 30.0, "starter"))
        self.assertNotIn("components", out)


class LogBoard(unittest.TestCase):
    def test_logged_drivers_parse_and_lead_with_the_tag(self):
        big = {"applied": True, "samples": ["s" * 40] * 120, "basis": "b" * 200}
        rows = [{"player": "Neemias Queta", "prop": "reb", "line": 7.0, "lean": "UNDER",
                 "absences": big, "drivers": {"x": "y" * 1300}},
                {"player": "Donovan Mitchell", "prop": "nba_fantasy_pts", "line": 40.0,
                 "lean": "UNDER", "absences": big, "drivers": {"x": "y" * 1300},
                 "post_kind": "single"}]
        sent = {}

        def fake_post(path, payload, timeout=None):
            sent["path"], sent["payload"] = path, payload
            return {"written": len(payload["picks"])}

        with mock.patch.object(store, "_post", fake_post):
            n = store.log_board(rows, "prizepicks", "2026-11-06",
                                star_player="Neemias Queta", season=2026)
        self.assertEqual(n, 2)
        docs = [p["drivers"] for p in sent["payload"]["picks"]]
        self.assertTrue(all(len(s) > 4000 for s in docs))
        parsed = [json.loads(s) for s in docs]
        self.assertEqual([p["post_kind"] for p in parsed], [None, "single"])
        self.assertTrue(all(s.startswith('{"post_kind": ') for s in docs))
        self.assertEqual(parsed[1]["absences"], big)
        recs = [dict(p, id=i, generated_at=T0, is_star=p["is_star"])
                for i, p in enumerate(sent["payload"]["picks"])]
        self.assertEqual([sv.is_single(r) for r in recs], [False, True])


if __name__ == "__main__":
    unittest.main()
