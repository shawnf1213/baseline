"""FREEZE_LOG 119 — women's Challenger v Challenger Break Points Won read off the
opponent-adjusted break rate (src/bp_points), switch BP_WTA_CVC (on since 2026-11-27).

Run: cd backend && python -m unittest discover -s tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import bp_points as BP  # noqa: E402

DAY = 86400
NOW = 1_800_000_000


def _row(e, ts, h, a, tour="WTA", cat="WTA 125", bh=4, ba=3, rg=10, surf="Clay", score="6-4 6-4"):
    """A stat-corpus row: home broke `bh` times, away `ba` times, `rg` return games each."""
    st = {"break points saved": [8.0 - ba, 8.0, 9.0 - bh, 9.0],      # [home saved, home faced, away saved, away faced]
          "return games played": [float(rg), None, float(rg), None]}
    return {"e": e, "ts": ts, "tour": tour, "cat": cat, "surf": surf, "ind": 0, "h": h, "a": a,
            "w": 1, "sc": 100, "st": st, "t": "Somewhere", "rnd": "Round of 32", "score": score}


def _mixed_rows():
    """Men's Challenger rows (players 1, 2) interleaved with women's rows: two
    125-level players (11, 12), a tour-level player (13) and an ITF player (14)."""
    rows = []
    for i in range(40):
        ts = NOW - 200 * DAY + i * 4 * DAY
        rows.append(_row(i, ts, 1, 2, tour="ATP", cat="Challenger", bh=2, ba=3, surf="Hard"))
        rows.append(_row(1000 + i, ts + 3600, 11, 12, cat="WTA 125"))
        rows.append(_row(2000 + i, ts + 7200, 13, 15, cat="WTA", bh=3, ba=4))
        rows.append(_row(3000 + i, ts + 9000, 14, 16, cat="ITF Women", bh=5, ba=4))
    rows.append(_row(4000, NOW - 5 * DAY, 11, 13, cat="WTA 125"))       # 125 regular v tour player
    rows.append(_row(4001, NOW - 4 * DAY, 11, 14, cat="WTA"))           # two sub-tour players at a tour event
    return sorted(rows, key=lambda r: (r["ts"], r["e"]))


def _package(tours):
    rp = BP.Replay(cal_since=NOW - BP.CAL_DAYS * DAY, tours=tours)
    for r in _mixed_rows():
        rp.update(r)
    return rp.package(NOW)


class _Pkg:
    """Install a package and the switch for one test."""

    def __init__(self, pk, on):
        self.pk, self.on = pk, on

    def __enter__(self):
        self.saved = (BP._state["pkg"], BP.WTA_CVC)
        BP._state["pkg"], BP.WTA_CVC = self.pk, self.on
        return self

    def __exit__(self, *exc):
        BP._state["pkg"], BP.WTA_CVC = self.saved


class SwitchAndScope(unittest.TestCase):

    def test_on_by_default(self):
        # released 2026-11-27 (operator: "ship it now"); BP_WTA_CVC=0 is the rollback
        if os.getenv("BP_WTA_CVC") is None:
            self.assertTrue(BP.WTA_CVC)
            self.assertEqual(BP.BUILD_TOURS, ("ATP", "WTA"))

    def test_off_reads_no_women(self):
        with _Pkg(_package(("ATP", "WTA")), on=False):
            self.assertIsNone(BP.matchup("11", "12", "Clay", "WTA", now=NOW))

    def test_cvc_reads_the_rate_without_the_mens_calibration(self):
        pk = _package(("ATP", "WTA"))
        pk["CAL"] = {"cvc": 1.25, "1": 1.30, "3": 0.8}          # men's cells: never applied to the women
        with _Pkg(pk, on=True):
            m = BP.matchup("11", "12", "Clay", "WTA", now=NOW)
            self.assertIsNotNone(m)
            self.assertTrue(m["wta_cvc"])
            self.assertTrue(m["challenger_v_challenger"])
            self.assertEqual(m["level_cal"], 1.0)
            self.assertAlmostEqual(m["rate_per_return_game"], m["rate_uncalibrated"], places=12)
            # player 11: 41 WTA 125 matches + 1 at a tour event; player 12: 40 WTA 125 matches
            self.assertAlmostEqual(m["level_avg"], 0.5 * ((41 + 2) / 42 + 1.0))
            self.assertGreater(m["base"], 0)
            # ITF player v 125 player at a tour event: still Challenger v Challenger
            self.assertIsNotNone(BP.matchup("11", "14", "Clay", "WTA", now=NOW))

    def test_every_other_womens_match_keeps_the_chain(self):
        with _Pkg(_package(("ATP", "WTA")), on=True):
            self.assertIsNone(BP.matchup("11", "13", "Clay", "WTA", now=NOW))      # 125 v tour
            self.assertIsNone(BP.matchup("13", "15", "Clay", "WTA", now=NOW))      # tour v tour
            self.assertIsNone(BP.matchup("11", "12", "Clay", "WTA", best_of_5=True, now=NOW))
            self.assertIsNone(BP.matchup("11", "99", "Clay", "WTA", now=NOW))      # unknown opponent

    def test_package_without_women_leaves_the_chain(self):
        with _Pkg(_package(("ATP",)), on=True):
            self.assertIsNone(BP.matchup("11", "12", "Clay", "WTA", now=NOW))


class MenUnchanged(unittest.TestCase):
    """The women's rows must not move one number on the men's side."""

    def test_mens_package_identical(self):
        a, b = _package(("ATP",)), _package(("ATP", "WTA"))
        men = {"1", "2"}
        for side in ("JR", "JS"):
            self.assertEqual({k: v for k, v in a[side].items() if k.split("|")[0] in men},
                             {k: v for k, v in b[side].items() if k.split("|")[0] in men})
        self.assertEqual({k: v for k, v in a["POP"].items() if k.startswith("ATP|")},
                         {k: v for k, v in b["POP"].items() if k.startswith("ATP|")})
        self.assertEqual(a["CAL"], b["CAL"])
        self.assertEqual(a["CAL_SUMS"], b["CAL_SUMS"])
        self.assertEqual({k: v for k, v in a["LV"].items() if k in men},
                         {k: v for k, v in b["LV"].items() if k in men})
        self.assertNotIn("WTA|All", a["POP"])
        self.assertIn("WTA|All", b["POP"])

    def test_mens_matchup_identical(self):
        a, b = _package(("ATP",)), _package(("ATP", "WTA"))
        with _Pkg(a, on=False):
            ma = BP.matchup("1", "2", "Hard", "ATP", now=NOW)
        with _Pkg(b, on=True):
            mb = BP.matchup("1", "2", "Hard", "ATP", now=NOW)
        mb.pop("wta_cvc")
        ma.pop("wta_cvc")
        self.assertEqual(ma, mb)

    def test_an_id_shared_across_tours_stays_apart(self):
        # the source reuses some ids across tours: a women's row carrying a man's id
        rows = _mixed_rows() + [_row(5000 + i, NOW - 30 * DAY + i * DAY, 1, 12, cat="ITF Women") for i in range(6)]
        rows.sort(key=lambda r: (r["ts"], r["e"]))
        pks = []
        for tours in (("ATP",), ("ATP", "WTA")):
            rp = BP.Replay(cal_since=NOW - BP.CAL_DAYS * DAY, tours=tours)
            for r in rows:
                rp.update(r)
            pks.append(rp.package(NOW))
        a, b = pks
        self.assertEqual(a["LV"]["1"], b["LV"]["1"])                   # the man's level: his matches only
        self.assertEqual({k: v for k, v in a["JR"].items() if k.startswith("1|")},
                         {k: v for k, v in b["JR"].items() if k.startswith("1|")})
        self.assertEqual(b["LV"]["WTA:1"], [6, 0, 0])                  # the women's rows under their own key

    def test_women_never_reach_the_calibration_cells(self):
        pk = _package(("ATP", "WTA"))
        n_men = sum(v[2] for v in pk["CAL_SUMS"].values())
        self.assertEqual(n_men, sum(v[2] for v in _package(("ATP",))["CAL_SUMS"].values()))


class StartupRebuild(unittest.TestCase):

    def test_stale_rules(self):
        fresh_men = {"version": 2, "built_at": 10**12, "tours": ["ATP"], "JR": {"x": 1}}
        fresh_both = dict(fresh_men, tours=["ATP", "WTA"])
        saved = BP.WTA_CVC
        try:
            BP.WTA_CVC = False
            self.assertFalse(BP._stale(fresh_men))
            BP.WTA_CVC = True
            self.assertTrue(BP._stale(fresh_men))                  # switched on: rebuild with the women
            self.assertTrue(BP._stale({k: v for k, v in fresh_men.items() if k != "tours"}))
            self.assertFalse(BP._stale(fresh_both))
            self.assertTrue(BP._stale(None))
        finally:
            BP.WTA_CVC = saved


if __name__ == "__main__":
    unittest.main()
