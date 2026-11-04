"""A tennis pick moved onto another day's recap (operator 2026-11-04: "Move the
whole ⭐ slip (Shubladze + Tjen) and Eala to Thursday").

The record gains `slate_override`, served as "slate_date" only on a moved
pick; /api/results/slate sets or clears it (admin). The bot's recap and the
website's Picks tab read it; the backend's own date rule (the ⭐ month record)
reads it too. These tests run the real database layer on in-memory SQLite.

    cd backend && python -m unittest tests.test_pick_slate -v
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import database  # noqa: E402


def _pick(**kw):
    r = {"player": "Alexandra Shubladze", "opponent": "Elena Pridankina",
         "prop_type": "Break Points Won", "line": 4.5, "model_projection": 5.2,
         "lean": "OVER", "confidence": 77.0, "result": "PENDING",
         "tournament": "Hong Kong, Hong Kong", "surface": "Hard", "pick_group": "potd",
         "is_potd": 1}
    r.update(kw)
    return r


class MovedPick(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = [mock.patch.object(database, "DATABASE_URL", "sqlite://")]
        for p in cls.p:
            p.start()
        database.init_db()
        if not database._READY:
            raise unittest.SkipTest("SQLAlchemy / SQLite unavailable")

    @classmethod
    def tearDownClass(cls):
        for p in reversed(cls.p):
            p.stop()

    def _row(self, pid):
        return [r for r in database.all_picks() if r.get("id") == pid][0]

    def test_unmoved_pick_carries_no_slate_date(self):
        pid = database.log_pick(_pick())["id"]
        self.assertNotIn("slate_date", self._row(pid))

    def test_move_and_clear(self):
        a = database.log_pick(_pick())["id"]
        b = database.log_pick(_pick(player="Janice Tjen", opponent="Joanna Garland",
                                    lean="UNDER", is_potd=0))["id"]
        self.assertEqual(database.set_slate_override([a, b], "2026-11-05"), 2)
        self.assertEqual(self._row(a)["slate_date"], "2026-11-05")
        self.assertEqual(self._row(b)["slate_date"], "2026-11-05")
        # Nothing else about the pick changes.
        r = self._row(a)
        self.assertEqual((r["result"], r["pick_group"], r["is_potd"], r["excluded_from_record"]),
                         ("PENDING", "potd", 1, 0))
        self.assertEqual(database.set_slate_override([a], None), 1)
        self.assertNotIn("slate_date", self._row(a))
        self.assertEqual(self._row(b)["slate_date"], "2026-11-05")

    def test_a_malformed_date_is_refused(self):
        pid = database.log_pick(_pick())["id"]
        with self.assertRaises(ValueError):
            database.set_slate_override([pid], "11/05")
        self.assertNotIn("slate_date", self._row(pid))

    def test_unknown_ids_are_skipped(self):
        self.assertEqual(database.set_slate_override([987654], "2026-11-05"), 0)

    def test_the_backend_date_rule_reads_the_move(self):
        # 11/4 03:01 UTC = 11/3 22:01 ET -> the noon rule says the 11/4 card.
        base = {"generated_at": "2026-11-04T03:01:14+00:00"}
        self.assertEqual(database._slate_date_of(base), "2026-11-04")
        self.assertEqual(database._slate_date_of(dict(base, slate_date="2026-11-05")), "2026-11-05")
        self.assertEqual(database._slate_date_of(dict(base, slate_date="garbage")), "2026-11-04")


if __name__ == "__main__":
    unittest.main()
