"""FREEZE_LOG 114 — ATP Break Points Won by level: the rolling level calibration
in src/bp_points and the ATP table's level split in props.bp_scenario_mixture.

Run: cd backend && python -m unittest discover -s tests
"""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import bp_points as BP  # noqa: E402
from src.calculations import props as P  # noqa: E402


class LevelSplit(unittest.TestCase):

    def test_no_level_is_the_old_mixture(self):
        for tour in ("ATP", "WTA"):
            for p in (0.2, 0.5, 0.8):
                for base in (1.2, 2.0, 3.1):
                    old = P.bp_scenario_mixture(p, 2.5, base, tour)
                    new = P.bp_scenario_mixture(p, 2.5, base, tour, level=None)
                    self.assertEqual(old["p_over"], new["p_over"])
                    self.assertEqual(old["mixture_mean"], new["mixture_mean"])

    def test_tour_level_moves_nothing(self):
        for p in (0.25, 0.6):
            old = P.bp_scenario_mixture(p, 2.5, 2.3, "ATP")
            top = P.bp_scenario_mixture(p, 2.5, 2.3, "ATP", level=2.0)
            self.assertAlmostEqual(old["p_over"], top["p_over"], places=12)
            self.assertAlmostEqual(old["mixture_mean"], top["mixture_mean"], places=12)

    def test_challenger_loser_keeps_the_level(self):
        # ATP Challenger level: the winner scenarios are untouched, the losses rise.
        old = P.bp_scenario_mixture(0.35, 2.5, 2.5, "ATP")
        new = P.bp_scenario_mixture(0.35, 2.5, 2.5, "ATP", level=1.0)
        for s in ("S1", "S2"):
            self.assertEqual(old["scaled_scenario_means"][s], new["scaled_scenario_means"][s])
        for s in ("S3", "S4"):
            self.assertGreater(new["scaled_scenario_means"][s], old["scaled_scenario_means"][s])
        self.assertGreater(new["p_over"], old["p_over"])
        self.assertAlmostEqual(new["level_part"], math.exp(0.1519), places=4)

    def test_loss_scale_formula(self):
        ls = math.exp(0.1519 * (2 - 0.6))
        scale = 2.2 / P._BP_BASE_POP["ATP"]
        r = P.bp_scenario_mixture(0.5, 2.5, 2.2, "ATP", level=0.6)
        self.assertAlmostEqual(r["loss_scale"], round(ls * (1 + (scale / ls - 1) * P.BP_LOSS_MATCHUP_WEIGHT), 3),
                               places=3)

    def test_wta_bo5_and_sweeps_untouched(self):
        for kw in ({"tour": "WTA"}, {"tour": "ATP", "match_format": "best_of_5"}):
            old = P.bp_scenario_mixture(0.4, 2.5, 2.4, **kw)
            new = P.bp_scenario_mixture(0.4, 2.5, 2.4, level=0.8, **kw)
            self.assertEqual(old["p_over"], new["p_over"], kw)
        old = P.bp_scenario_mixture(0.4, 2.5, 2.4, "ATP", loss_weight=0.5)
        new = P.bp_scenario_mixture(0.4, 2.5, 2.4, "ATP", loss_weight=0.5, level=0.8)
        self.assertEqual(old["p_over"], new["p_over"])

    def test_switch_off(self):
        saved = P.BP_LEVEL_SPLIT
        try:
            P.BP_LEVEL_SPLIT = False
            old = P.bp_scenario_mixture(0.35, 2.5, 2.5, "ATP")
            new = P.bp_scenario_mixture(0.35, 2.5, 2.5, "ATP", level=1.0)
            self.assertEqual(old["p_over"], new["p_over"])
        finally:
            P.BP_LEVEL_SPLIT = saved

    def test_fair_line_passes_level(self):
        self.assertGreaterEqual(P.bp_fair_line(0.3, 2.6, "ATP", level=0.5), P.bp_fair_line(0.3, 2.6, "ATP"))


def _row(e, ts, h, a, cat="Challenger", bh=2, ba=3, rg=10, score="6-4 6-4", t="Somewhere"):
    """A stat-corpus row: home broke `bh` times, away `ba` times, 10 return games each."""
    st = {"break points saved": [5.0 - ba, 5.0, 6.0 - bh, 6.0],      # [home saved, home faced, away saved, away faced]
          "return games played": [float(rg), None, float(rg), None]}
    return {"e": e, "ts": ts, "tour": "ATP", "cat": cat, "surf": "Hard", "ind": 0, "h": h, "a": a,
            "w": 1, "sc": 100, "st": st, "t": t, "rnd": "Round of 32", "score": score}


class ChallengerVChallenger(unittest.TestCase):
    """FREEZE_LOG 116: detected by the players, whatever the event."""

    def test_cell_rules(self):
        chall, itf, tour, thin = [0, 20, 0], [20, 0, 0], [0, 2, 30], [0, 4, 0]
        self.assertEqual(BP._cell(chall, itf)[0], "cvc")           # a Challenger regular v an ITF player
        self.assertEqual(BP._cell(chall, chall), ("cvc", 1.0))
        self.assertEqual(BP._cell(tour, itf)[0], "1")               # tour v wildcard: NOT averaged into C-v-C
        self.assertEqual(BP._cell(tour, tour)[0], "3")
        self.assertEqual(BP._cell(chall, thin)[0], "1")             # one level unknown: the known one's band
        self.assertEqual(BP._cell(thin, thin, fallback=2), ("3", None))
        self.assertEqual(BP._cell(None, None), (None, None))

    def test_qualifying_at_a_tour_event_is_cvc(self):
        now = 1_800_000_000
        rp = BP.Replay(cal_since=now - BP.CAL_DAYS * 86400)
        for i in range(30):                                  # two Challenger regulars...
            rp.update(_row(i, now - 200 * 86400 + i * 86400, 1, 2, cat="Challenger"))
        rp.update(_row(500, now - 3 * 86400, 1, 2, cat="ATP", t="Brisbane, Australia"))   # ...meet in a tour qualifier
        pk = rp.package(now)
        self.assertEqual(list(pk["CAL_SUMS"]), ["cvc"])
        self.assertEqual(pk["CAL_SUMS"]["cvc"][2], 2)

    def test_results_without_statistics_count_for_levels_only(self):
        now = 1_800_000_000
        rp = BP.Replay(cal_since=now - BP.CAL_DAYS * 86400)
        for i in range(8):
            r = _row(i, now - 30 * 86400 + i * 86400, 1, 2, cat="ITF Men")
            r["st"] = None
            rp.update(r)
        pk = rp.package(now)
        self.assertEqual(pk["LV"]["1"], [8, 0, 0])
        self.assertEqual(pk["JR"], {})
        self.assertEqual(pk["CAL_SUMS"], {})


class LevelCalibration(unittest.TestCase):

    def test_levels_and_band_sums(self):
        now = 1_800_000_000
        rp = BP.Replay(cal_since=now - BP.CAL_DAYS * 86400)
        day = 86400
        # an old block builds factors, a recent block feeds the calibration
        for i in range(40):
            rp.update(_row(i, now - 200 * day + i * day, 1, 2, cat="ITF Men"))
        for i in range(10):
            rp.update(_row(100 + i, now - 20 * day + i * day, 1, 2, cat="ITF Men"))
        pk = rp.package(now)
        self.assertEqual(pk["version"], 2)
        self.assertEqual(pk["LV"]["1"], [50, 0, 0])            # every match counts toward the level
        self.assertIn("cvc", pk["CAL"])                        # two sub-tour players: Challenger v Challenger
        b, pred, n = pk["CAL_SUMS"]["cvc"]
        self.assertEqual(n, 20)                                # 10 recent matches x 2 sides
        self.assertEqual(b, 10 * (2 + 3))
        self.assertAlmostEqual(pk["CAL"]["cvc"], (b + BP.CAL_K) / (pred + BP.CAL_K), places=4)

    def test_bo5_and_old_matches_stay_out(self):
        now = 1_800_000_000
        rp = BP.Replay(cal_since=now - BP.CAL_DAYS * 86400)
        for i in range(30):
            rp.update(_row(i, now - 300 * 86400 + i * 86400, 1, 2, cat="ATP"))
        rp.update(_row(900, now - 5 * 86400, 1, 2, cat="ATP", score="6-4 3-6 6-4 6-4"))
        rp.update(_row(901, now - 4 * 86400, 1, 2, cat="ATP", t="Wimbledon"))
        self.assertEqual(rp.package(now)["CAL_SUMS"], {})

    def test_matchup_applies_the_band_factor(self):
        now = 1_800_000_000
        rp = BP.Replay(cal_since=now - BP.CAL_DAYS * 86400)
        for i in range(60):
            rp.update(_row(i, now - 120 * 86400 + i * 2 * 86400, 1, 2))
        pk = rp.package(now)
        pk["CAL"] = {"cvc": 1.10, "1": 1.30}
        saved = BP._state["pkg"]
        try:
            BP._state["pkg"] = pk
            m = BP.matchup("1", "2", "Hard", "ATP", now=now)
            self.assertEqual(m["level_band"], "cvc")
            self.assertTrue(m["challenger_v_challenger"])
            self.assertAlmostEqual(m["level_avg"], 1.0)
            self.assertAlmostEqual(m["rate_per_return_game"], m["rate_uncalibrated"] * 1.10, places=10)
            m5 = BP.matchup("1", "2", "Hard", "ATP", best_of_5=True, now=now)
            self.assertEqual(m5["level_cal"], 1.0)              # best of five: no calibration
            BP.LEVEL_CAL, was = False, BP.LEVEL_CAL
            try:
                self.assertEqual(BP.matchup("1", "2", "Hard", "ATP", now=now)["level_cal"], 1.0)
            finally:
                BP.LEVEL_CAL = was
        finally:
            BP._state["pkg"] = saved

    def test_v1_package_still_reads(self):
        now = 1_800_000_000
        rp = BP.Replay()
        for i in range(30):
            rp.update(_row(i, now - 100 * 86400 + i * 86400, 1, 2))
        pk = rp.package(now)
        for k in ("LV", "CAL", "CAL_SUMS", "cal_since"):
            pk.pop(k)
        pk["version"] = 1
        saved = BP._state["pkg"]
        try:
            BP._state["pkg"] = pk
            m = BP.matchup("1", "2", "Hard", "ATP", now=now)
            self.assertEqual(m["level_cal"], 1.0)
            self.assertIsNone(m["level_avg"])
            self.assertAlmostEqual(m["rate_per_return_game"], m["rate_uncalibrated"])
        finally:
            BP._state["pkg"] = saved


if __name__ == "__main__":
    unittest.main()
