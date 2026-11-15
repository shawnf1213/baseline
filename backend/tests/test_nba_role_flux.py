"""2026.11.15-role-flux: a player whose role is in flux tonight has his minutes
scored as volatile in the framework confidence; nothing else moves."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nba import props, confidence, versions, client  # noqa: E402


def snap(players):
    """players: {pid: (name, games, starts, role)}"""
    s = {"players": {}, "by_key": {}}
    for pid, (name, g, st, role) in players.items():
        s["players"][pid] = {"player": name, "games": g, "starts": st, "role": role}
        s["by_key"][client._norm_name(name)] = pid
    return s


SNAP = snap({
    "1": ("Bench Guy", 12, 1, "bench"),
    "2": ("Star Guard", 12, 12, "starter"),
    "3": ("Fill In", 12, 5, "starter"),
    "4": ("Regular Starter", 12, 11, "starter"),
    "5": ("Rookie", 2, 0, "bench"),
})


class RoleFlux(unittest.TestCase):
    def test_promotion(self):
        ab = {"absent": ["Star Guard"], "fitted": {"mates": [{"name": "Star Guard", "state": "out"}]}}
        f = props.role_flux({"player": "Bench Guy", "player_id": "1"}, ab, snap=SNAP)
        self.assertEqual(f["kind"], "promotion")
        self.assertIn("Star Guard", f["mates"])

    def test_promotion_from_the_report_alone(self):
        # a pairing-priced teammate is not in the fitted mates; the report's out list counts
        ab = {"absent": ["Star Guard"], "fitted": {"mates": []}}
        f = props.role_flux({"player": "Bench Guy", "player_id": "1"}, ab, snap=SNAP)
        self.assertEqual(f["kind"], "promotion")

    def test_demotion(self):
        ab = {"absent": [], "fitted": {"mates": [{"name": "Star Guard", "state": "back"}]}}
        f = props.role_flux({"player": "Fill In", "player_id": "3"}, ab, snap=SNAP)
        self.assertEqual(f["kind"], "demotion")

    def test_usual_starter_is_not_in_flux(self):
        ab = {"absent": ["Star Guard"], "fitted": {"mates": [{"name": "Star Guard", "state": "out"},
                                                             {"name": "Fill In", "state": "back"}]}}
        self.assertIsNone(props.role_flux({"player": "Regular Starter", "player_id": "4"}, ab, snap=SNAP))

    def test_a_bench_mate_out_is_not_flux(self):
        ab = {"absent": ["Bench Guy"], "fitted": {"mates": [{"name": "Bench Guy", "state": "out"}]}}
        self.assertIsNone(props.role_flux({"player": "Fill In", "player_id": "3"}, ab, snap=SNAP))

    def test_thin_sample_and_no_snapshot(self):
        ab = {"absent": ["Star Guard"], "fitted": {"mates": []}}
        self.assertIsNone(props.role_flux({"player": "Rookie", "player_id": "5"}, ab, snap=SNAP))
        self.assertIsNone(props.role_flux({"player": "Bench Guy", "player_id": "1"}, ab, snap={}))
        self.assertIsNone(props.role_flux({}, ab, snap=SNAP))

    def test_never_raises(self):
        self.assertIsNone(props.role_flux({"player": "Bench Guy"}, {"fitted": {"mates": ["junk", 3]}},
                                          snap={"players": None}))


class ConfidenceComponent(unittest.TestCase):
    U = {"games": 40, "rotation": "stable", "minutes_cv": 0.12, "stats": {"pts": 20.0},
         "stats_current": {"pts": 20.0}, "games_current": 12}

    def comp(self, u):
        c = confidence.calculate_confidence(usage=u, stat="pts", prop="pts", projection=23.0, line=20.5,
                                            sigma=6.0, opponent_known=True, vacuum=None, rest={},
                                            early_cap=False, recency_current=True)
        return c

    def test_flux_scores_volatile(self):
        base = self.comp(dict(self.U))
        flux = self.comp(dict(self.U, role_flux={"kind": "promotion", "basis": "bench player with X out"}))
        self.assertEqual(base["breakdown"]["minutes_stability"]["score"], 8)
        self.assertEqual(flux["breakdown"]["minutes_stability"]["score"], -14)
        self.assertIn("role in flux", flux["breakdown"]["minutes_stability"]["label"])
        self.assertLess(flux["confidence"], base["confidence"])
        # nothing else in the breakdown moves
        for k, v in base["breakdown"].items():
            if k in ("minutes_stability", "bonus_cap"):
                continue
            self.assertEqual(v.get("score"), flux["breakdown"][k].get("score"), k)
        self.assertEqual(base["evr"], flux["evr"])


class Versions(unittest.TestCase):
    def test_tag(self):
        self.assertEqual(versions.MODEL_VERSION, "2026.11.15-role-flux")
        self.assertFalse(versions.applies("role_flux", "2026.11.03-calibrated"))
        self.assertTrue(versions.applies("role_flux", None))
        self.assertEqual(versions.previous(), "2026.11.03-calibrated")

    def test_nfl_default_is_v4(self):
        from nfl import versions as nv
        self.assertEqual(nv._LIVE_DEFAULT, "2026.11.15-nfl-v4")


if __name__ == "__main__":
    unittest.main()
