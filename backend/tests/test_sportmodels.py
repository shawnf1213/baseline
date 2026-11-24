"""src/sportmodels.py — the registry the Board and the Projections tab read
(FREEZE_LOG 108/109): live per sport and per market, the package's own
readiness, labels from the package or the books layer. Offline."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import sportmodels  # noqa: E402


class Registry(unittest.TestCase):
    def setUp(self):
        import nhl.model as nm
        self.nm = nm

    def test_nhl_catalog_live_markets_and_labels(self):
        with mock.patch.object(self.nm, "ready", lambda: True):
            cat = {c["sport"]: c for c in sportmodels.catalog()}
            self.assertIn("nhl", cat)
            self.assertEqual([m["key"] for m in cat["nhl"]["markets"]], ["shots", "blocked_shots", "hits", "saves"])
            self.assertEqual(cat["nhl"]["markets"][0]["label"], "Shots on Goal")
            self.assertEqual(cat["nhl"]["model_version"], self.nm.MODEL_VERSION)

    def test_not_ready_is_shown_nowhere(self):
        with mock.patch.object(self.nm, "ready", lambda: False):
            self.assertTrue(sportmodels.live("nhl"))
            self.assertFalse(sportmodels.shown("nhl"))
            self.assertNotIn("nhl", [c["sport"] for c in sportmodels.catalog()])
            self.assertEqual(sportmodels.price_board("nhl", [{"player": "Connor McDavid", "player_key": "connor mcdavid",
                                                              "market": "shots", "line": 2.5}]), {})
            self.assertEqual(sportmodels.project("nhl", "Connor McDavid", "shots", 2.5), {})
            self.assertEqual(sportmodels.search("nhl", "mcd"), [])

    def test_held_market_and_env_rollback(self):
        with mock.patch.object(self.nm, "ready", lambda: True):
            self.assertEqual(sportmodels.project("nhl", "Connor McDavid", "hockey_points", 1.5), {})   # held
            with mock.patch.dict(os.environ, {"NHL_MODEL_LIVE": "0"}):
                self.assertFalse(sportmodels.live("nhl"))
                self.assertNotIn("nhl", [c["sport"] for c in sportmodels.catalog()])

    def test_unbuilt_sport_is_absent(self):
        self.assertFalse(sportmodels.live("lol"))
        self.assertEqual(sportmodels.price_board("lol", []), {})


if __name__ == "__main__":
    unittest.main()


class Ncaab(unittest.TestCase):
    def test_function_markets_labels_and_readiness(self):
        import ncaab.model as cm
        with mock.patch.object(cm, "ready", lambda: True):
            self.assertIn("points", sportmodels.live_markets("cbb"))
            self.assertNotIn("blocks", sportmodels.live_markets("cbb"))          # failed its backtest
            cat = {c["sport"]: c for c in sportmodels.catalog()}
            self.assertIn("cbb", cat)
            labels = {m["key"]: m["label"] for m in cat["cbb"]["markets"]}
            self.assertEqual(labels["pts_reb_ast"], "Pts + Reb + Ast")
            self.assertTrue(all(isinstance(v, str) for v in labels.values()))
        with mock.patch.object(cm, "ready", lambda: False):
            self.assertNotIn("cbb", [c["sport"] for c in sportmodels.catalog()])
