"""FREEZE_LOG 65 — level-aware scenario games and scenario-split double faults.

Run: cd backend && python -m unittest discover -s tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.calculations import props as P  # noqa: E402


def _loser(sg, s):
    """The loser's games in scenario s (opponent in S1/S2, player in S3/S4)."""
    return sg[s][1][0] if s in ("S1", "S2") else sg[s][0][0]


class LevelAwareGames(unittest.TestCase):

    def test_no_levels_is_the_old_cells(self):
        for tour in ("ATP", "WTA"):
            for p in (0.2, 0.5, 0.86):
                self.assertEqual(P.scenario_games(p, tour), P.scenario_games(p, tour, levels=None))

    def test_low_level_matches_widen(self):
        # Two ITF-level players: the loser takes fewer games than the pooled cell.
        for tour in ("ATP", "WTA"):
            base = P.scenario_games(0.75, tour)
            low = P.scenario_games(0.75, tour, levels=(0.2, 0.2))
            for s in ("S1", "S2", "S3", "S4"):
                self.assertLess(_loser(low, s), _loser(base, s), (tour, s))
                # the winner's games never move
                w = 0 if s in ("S1", "S2") else 1
                self.assertEqual(low[s][w], base[s][w])

    def test_tour_v_tour_narrows(self):
        base = P.scenario_games(0.85, "WTA")
        top = P.scenario_games(0.85, "WTA", levels=(2.0, 2.0))
        self.assertGreater(_loser(top, "S1"), _loser(base, "S1"))

    def test_tour_v_challenger_barely_moves(self):
        # The pooled fit was already right here (FREEZE_LOG 65): |shift| < 0.1 game.
        base = P.scenario_games(0.88, "WTA")
        cross = P.scenario_games(0.88, "WTA", levels=(2.0, 1.0))
        self.assertLess(abs(_loser(cross, "S1") - _loser(base, "S1")), 0.1)

    def test_best_of_five_untouched(self):
        self.assertEqual(P.scenario_games(0.8, "ATP", "best_of_5"),
                         P.scenario_games(0.8, "ATP", "best_of_5", levels=(0.2, 0.2)))

    def test_flag_off(self):
        old = P.SCEN_LEVEL_ADJ
        try:
            P.SCEN_LEVEL_ADJ = False
            self.assertEqual(P.scenario_games(0.75, "ATP"),
                             P.scenario_games(0.75, "ATP", levels=(0.2, 0.2)))
        finally:
            P.SCEN_LEVEL_ADJ = old

    def test_ptgw_and_spread_follow(self):
        a = P.ptgw_scenario_mixture(0.7, 11.5, "ATP")["mixture_mean"]
        b = P.ptgw_scenario_mixture(0.7, 11.5, "ATP", levels=(0.3, 0.3))["mixture_mean"]
        self.assertNotEqual(a, b)
        sp = {"S1": 0.5, "S2": 0.2, "S3": 0.12, "S4": 0.18}
        self.assertNotEqual(P.game_spread_mixture(sp, -3.5, "ATP")["p_cover"],
                            P.game_spread_mixture(sp, -3.5, "ATP", levels=(0.3, 0.3))["p_cover"])


class ScenarioDoubleFaults(unittest.TestCase):

    def test_no_df_svc_is_face_value(self):
        a = P.fantasy_score_mixture(0.86, 1.0, 3.0, 2.1, 22.5, "WTA")
        b = P.fantasy_score_mixture(0.86, 1.0, 3.0, 2.1, 22.5, "WTA", df_svc=None)
        self.assertEqual(a, b)

    def test_straight_sets_win_carries_fewer(self):
        # A favourite's straight-sets win is shorter AND cleaner: its score rises,
        # a lost decider's falls.
        a = P.fantasy_score_mixture(0.86, 1.0, 3.0, 2.1, 22.5, "WTA")["scenario_breakdown"]
        b = P.fantasy_score_mixture(0.86, 1.0, 3.0, 2.1, 22.5, "WTA", df_svc=9.8)["scenario_breakdown"]
        self.assertGreater(b["S1"]["fs_mu"], a["S1"]["fs_mu"])
        self.assertLess(b["S3"]["fs_mu"], a["S3"]["fs_mu"])

    def test_more_double_faults_lowers_the_score(self):
        lo = P.fantasy_score_mixture(0.7, 2.0, 1.0, 2.2, 20.5, "ATP", df_svc=10.0)["p_over"]
        hi = P.fantasy_score_mixture(0.7, 2.0, 5.0, 2.2, 20.5, "ATP", df_svc=10.0)["p_over"]
        self.assertGreater(lo, hi)

    def test_fair_line_and_projection_carry_it(self):
        a = P.project_fantasy_score(0.86, 1.0, 3.0, 2.1, 22.5, "WTA")
        b = P.project_fantasy_score(0.86, 1.0, 3.0, 2.1, 22.5, "WTA", levels=(1.97, 0.32), df_svc=9.8)
        self.assertGreater(b["projection"], a["projection"])


if __name__ == "__main__":
    unittest.main()
