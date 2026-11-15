"""NFL v4 candidate (2026-11-15): part-way share normalisation and v4's own
residual table, held behind the live pin (v3 stays live).

Checks:
- the registry: v4 is tagged, the live build is still v3, v4 applies only when
  asked for, the ladder stops at the live build;
- model2.project_team on a synthetic team: partial=False is v3's arithmetic
  (shares normalised all the way: the backs' shares add up to the backs' total),
  partial=True moves each man exactly NORM_PARTIAL of the way, on both the
  certain-rotation path and the participation (NFL_V2_FIX) path;
- dist2.p_over: v4=False is v3's table and CAL to the digit; v4=True reads
  _ratios4 and keeps v3's CAL.

Synthetic data only — nothing is downloaded.
"""
import math
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from nfl import versions  # noqa: E402
from nfl import model2 as m2  # noqa: E402
from nfl import dist2  # noqa: E402

V3, V4 = "2026.11.03-nfl-v3", "2026.11.15-nfl-v4"
SEASON = 2031          # a season no cache holds


def _team_week(week, opp="BBB"):
    return {"season": SEASON, "week": week, "opp": opp, "targets": 34.0, "carries": 26.0,
            "dropbacks": 38.0, "attempts": 36.0, "sacks": 2.0, "plays": 64.0,
            "spread": -3.0, "total": 44.5}


def _game(k, week, team, tgt=0.0, rec=0.0, ry=0.0, car=0.0, rush=0.0, snap=0.7):
    tg = _team_week(week)
    return {"season": SEASON, "team": team, "week": week, "opp": tg["opp"], "tgt": tgt, "rec": rec,
            "rec_yds": ry, "car": car, "rush_yds": rush, "att": 0.0, "cmp": 0.0, "pass_yds": 0.0,
            "sk": 0.0, "drop": 0.0, "snap": snap, "ts": tgt / tg["targets"], "cs": car / tg["carries"],
            "ds": 0.0}


def fixture():
    """Team AAA, weeks 1-4: RB1 takes ~60% of the carries, RB2 ~25%, RB3 a few;
    three pass-catchers. In week 5 RB2 is out — his share must be re-spread."""
    team = "AAA"
    players = {
        "rb one": [(0, 0, 0, 16, 70), (2, 2, 15, 15, 60), (1, 1, 8, 15, 66), (3, 2, 20, 16, 72)],
        "rb two": [(1, 1, 6, 7, 30), (1, 1, 5, 6, 25), (0, 0, 0, 7, 28), (1, 0, 0, 6, 22)],
        "rb three": [(0, 0, 0, 2, 8), (0, 0, 0, 3, 10), (0, 0, 0, 2, 6), (0, 0, 0, 3, 12)],
        "wr one": [(10, 7, 90, 0, 0), (9, 6, 80, 0, 0), (11, 8, 100, 0, 0), (8, 5, 70, 0, 0)],
        "wr two": [(7, 4, 50, 0, 0), (6, 4, 45, 0, 0), (8, 5, 60, 0, 0), (7, 5, 55, 0, 0)],
        "te one": [(5, 4, 35, 0, 0), (6, 4, 40, 0, 0), (4, 3, 30, 0, 0), (5, 4, 38, 0, 0)],
    }
    pos = {"rb one": "RB", "rb two": "RB", "rb three": "RB", "wr one": "WR", "wr two": "WR", "te one": "TE"}
    cur = {"teams": {team: {w: _team_week(w) for w in (1, 2, 3, 4, 5)}},
           "players": {}, "played": {}, "pos": dict(pos), "names": {k: k.title() for k in pos},
           "league": {"plays": 62.0, "pass_rate": 0.6, "tpd": 0.89}, "pg": {}}
    for k, gs in players.items():
        for w, (tgt, rec, ry, car, rush) in enumerate(gs, start=1):
            g = _game(k, w, team, tgt, rec, ry, car, rush)
            cur["players"].setdefault(k, []).append(g)
            cur["pg"][(team, w, k)] = g
            cur["played"].setdefault((team, w), set()).add(k)
    empty = {"teams": {}, "players": {}, "played": {}, "pos": {}, "names": {}, "league": {}, "pg": {}}
    return team, cur, empty


class _Model(unittest.TestCase):

    def setUp(self):
        self.team, cur, empty = fixture()
        self._saved = dict(m2._PREP)
        m2._PREP[SEASON] = cur
        m2._PREP[SEASON - 1] = empty
        self.p_def = mock.patch.object(m2, "_def_factors", return_value={})
        self.p_def.start()

    def tearDown(self):
        self.p_def.stop()
        m2._PREP.clear()
        m2._PREP.update(self._saved)

    def project(self, partial, avail=None):
        active = {"rb one", "rb three", "wr one", "wr two", "te one"}      # RB2 out
        return m2.project_team(self.team, SEASON, 5, active=active, opponent="BBB",
                               spread=-3.0, total=44.5, avail=avail, shares=True, partial=partial)


class Registry(unittest.TestCase):

    def test_v4_is_tagged_and_live(self):
        # Held 11/15 morning (FREEZE_LOG 92), shipped the same day (FREEZE_LOG 93).
        self.assertIn(V4, versions.tags())
        self.assertEqual(versions.tags()[-1], V4)
        self.assertEqual(versions._LIVE_DEFAULT, V4)       # the code default is v4
        if not os.getenv("NFL_LIVE_VERSION"):
            self.assertEqual(versions.LIVE_VERSION, V4)
            self.assertEqual(versions.MODEL_VERSION, V4)
            self.assertTrue(versions.applies("v4_share"))   # live build: v4
            self.assertEqual(versions.ladder()[-1], V4)
        self.assertFalse(versions.applies("v4_share", V3))  # pricing AS v3 stays v3
        self.assertTrue(versions.applies("v4_share", V4))
        self.assertTrue(versions.applies("v2_fix", V4))     # v4 carries v3's fix
        self.assertEqual(versions.previous(V4), V3)


class Normalisation(_Model):

    def test_v3_normalises_all_the_way(self):
        rows = self.project(partial=False)
        backs = [k for k, r in rows.items() if r["position"] == "RB"]
        total = m2._rb_carry_share(self.team, SEASON, 5)
        self.assertAlmostEqual(sum(rows[k]["cs"] for k in backs), total, places=9)
        recv = [k for k, r in rows.items() if r["position"] in ("WR", "TE", "RB")]
        self.assertAlmostEqual(sum(rows[k]["ts"] for k in recv), m2.TOT_TARGETS, places=9)

    def raw(self, avail=None):
        """Raw (un-normalised) shares: v4's path with NORM_PARTIAL at 0."""
        with mock.patch.dict(m2.NORM_PARTIAL, {"cs": 0.0, "ts": 0.0}):
            return self.project(partial=True, avail=avail)

    def check_partial(self, v3, v4, raw):
        members = {"cs": [k for k, r in v3.items() if r["position"] == "RB"],
                   "ts": [k for k, r in v3.items() if r["position"] in ("WR", "TE", "RB")]}
        for metric, ks in members.items():
            a = m2.NORM_PARTIAL[metric]
            for k in ks:
                f = v3[k][metric] / raw[k][metric]        # v3's full factor
                self.assertAlmostEqual(v4[k][metric], raw[k][metric] * (1.0 + a * (f - 1.0)),
                                       places=12, msg=f"{k} {metric}")

    def test_v4_moves_part_of_the_way(self):
        v3 = self.project(partial=False)
        v4 = self.project(partial=True)
        self.check_partial(v3, v4, self.raw())
        # RB2 out: RB1's factor is above 1, and v4 gives him less than v3 did
        self.assertGreater(v3["rb one"]["norm"]["cs"], 1.0)
        self.assertLess(v4["rb one"]["carries"], v3["rb one"]["carries"])
        # the means follow the volume; the rates are untouched
        self.assertEqual(v4["rb one"]["ypc"], v3["rb one"]["ypc"])
        self.assertAlmostEqual(v4["rb one"]["mu"]["rush_yards"] / v3["rb one"]["mu"]["rush_yards"],
                               v4["rb one"]["carries"] / v3["rb one"]["carries"], places=9)

    def test_v4_on_the_participation_path(self):
        avail = {"ts": {"rb one": 0.99, "rb three": 0.6, "wr one": 0.97, "wr two": 0.9, "te one": 0.8},
                 "cs": {"rb one": 0.98, "rb three": 0.6, "wr one": 1.0, "wr two": 1.0, "te one": 1.0}}
        v3 = self.project(partial=False, avail=avail)
        v4 = self.project(partial=True, avail=avail)
        self.check_partial(v3, v4, self.raw(avail))
        # quarterbacks' dropbacks and every rate are untouched by v4
        for k in v3:
            for f in ("cr", "ypt", "ypc", "ds"):
                self.assertEqual(v4[k][f], v3[k][f])

    def test_partial_false_is_the_default(self):
        a = self.project(partial=False)
        b = m2.project_team(self.team, SEASON, 5, active={"rb one", "rb three", "wr one", "wr two", "te one"},
                            opponent="BBB", spread=-3.0, total=44.5, shares=True)
        for k in a:
            self.assertEqual(a[k]["mu"], b[k]["mu"])


class Probability(unittest.TestCase):

    def _v3_by_hand(self, prop, mu, line, vol):
        b = dist2._band(prop, vol)
        raw = min(0.995, max(0.005, 1.0 - dist2._cdf(b["q"], line / mu)))
        a, s = dist2.CAL[prop]
        z = a + s * math.log(raw / (1 - raw))
        return round(1.0 / (1.0 + math.exp(-z)), 4), b["q"][49]

    def test_v3_unchanged(self):
        for prop, mu, line, vol in (("rush_yards", 62.0, 55.5, 15.0), ("pass_yards", 240.0, 229.5, 33.0),
                                    ("receiving_yards", 48.0, 44.5, 6.2), ("receptions", 4.4, 3.5, 6.0)):
            e = dist2.p_over(prop, mu, line, vol)
            p, med = self._v3_by_hand(prop, mu, line, vol)
            self.assertEqual(e["p_over"], p)
            self.assertEqual(e["median_ratio"], med)
            self.assertTrue(e["basis"].startswith("v2 walk-forward"))
            self.assertEqual(dist2.p_over(prop, mu, line, vol, v4=False), e)

    def test_v4_reads_its_table_and_keeps_v3_cal(self):
        self.assertTrue(dist2.RESID_TABLE_V4)
        prop, mu, line, vol = "rush_yards", 62.0, 55.5, 15.0
        e = dist2.p_over(prop, mu, line, vol, v4=True)
        b = dist2._band(prop, vol, dist2.RESID_TABLE_V4)
        raw = min(0.995, max(0.005, 1.0 - dist2._cdf(b["q"], line / mu)))
        self.assertEqual(e["p_over_raw"], round(raw, 4))
        self.assertEqual(e["p_over"], round(dist2.calibrated(raw, prop), 4))   # v3's CAL
        self.assertEqual(e["median_ratio"], b["q"][49])
        self.assertTrue(e["basis"].startswith("v4 walk-forward"))
        for p in ("receptions", "receiving_yards", "rush_yards", "pass_yards"):
            bands = dist2.RESID_TABLE_V4[p]
            self.assertEqual([(x["lo"], x["hi"]) for x in bands],
                             [(x["lo"], x["hi"]) for x in dist2.RESID_TABLE[p]])
            for x in bands:
                self.assertEqual(len(x["q"]), 99)
                self.assertEqual(x["q"], sorted(x["q"]))


if __name__ == "__main__":
    unittest.main()
