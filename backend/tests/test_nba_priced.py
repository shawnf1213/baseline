"""The NBA every-priced-line record carries what the board ranks by (operator
2026-11-04: "Log framework confidence on NBA priced lines").

Since 2026.11.03-calibrated `confidence` is the calibrated chance members see,
while the board still qualifies and ranks by `confidence_framework` and
`edge_sd` (nba.board._passes / _rank_key). The record kept only `confidence`,
and its export dropped `edge_sd`, so the 11/04 calibrated-ranking backtest
could not rebuild the live ranking on 11.03 lines. These tests pin:
  * the priced row now carries confidence_framework, p_under, p_push and the
    calibration slope (conf_k, p_hit) beside the unchanged `confidence`;
  * every field the row carried before is byte-identical;
  * the scan row is never touched (the board posts exactly what it did);
  * the backend stores and serves them (edge_sd for past lines too); and
  * a served row re-ranks and re-qualifies exactly as the scan row did.

    cd backend && python -m unittest tests.test_nba_priced -v

Nothing here touches the network or Postgres: the durable cache is a dict and
the bot's POST is answered by src/nba_priced.py through a JSON round trip.
"""
import copy
import datetime as dt
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import database, nba_priced  # noqa: E402
from nba import board, calibration, pricedlines  # noqa: E402


class FakeCache:
    """src.database's durable cache, in memory; values go through JSON."""

    def __init__(self):
        self.rows = {}

    def cache_get(self, key):
        v = self.rows.get(key)
        return json.loads(v) if v is not None else None

    def cache_set(self, key, value, ttl_seconds=None):
        self.rows[key] = json.dumps(value)
        return True

    def cache_values_with_prefix(self, prefix, limit=50000):
        return [json.loads(v) for k, v in self.rows.items() if k.startswith(prefix)][:limit]

    def patches(self):
        return [mock.patch.object(database, n, getattr(self, n))
                for n in ("cache_get", "cache_set", "cache_values_with_prefix")]


class _Resp:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        return None

    def json(self):
        return self._data


def _tipoff(hours=6.0):
    t = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=hours)
    return t.strftime("%Y-%m-%dT%H:%MZ")


def scan_row(**kw):
    """One row in nba.props.project / nba.board.scan_board's shape (11.03)."""
    r = {"player": "Jalen Brunson", "team": "NYK", "opponent": "BOS", "prop": "pts", "line": 24.5,
         "lean": "OVER", "projection": 26.1, "projection_mean": 26.4, "fair_line": 26.1,
         "p_over": 0.6123, "p_under": 0.3877, "p_push": 0.0, "edge": 1.6, "edge_sd": 0.214,
         "confidence": 52, "confidence_framework": 66,
         "conf_shadow": {"p_side": 0.6123, "p_hit": 0.5233, "shadow_conf": 52, "k": 0.2037,
                         "basis": "fitted"},
         "minutes": 35.2, "rotation": "starter", "minutes_base": 34.8,
         "minutes_components": {"usage": 34.8},
         "absences": {"applied": True, "minutes_factor": 1.01}, "minutes_role": {"role": "starter"},
         "minutes_prev": 35.0, "opponent_absences": {"delta": 0.4, "out": ["X Guy"]},
         "position_defence": {}, "qualified": True, "early_season": False, "games_current": 6,
         "prior_season_only": False, "availability": "", "tipoff": "2026-11-05T00:30Z",
         "model_version": "2026.11.03-calibrated"}
    r.update(kw)
    return r


# _row's output for scan_row() BEFORE this change (captured 2026-11-04 by
# running the committed, deployed _row on this fixture). Every one of these
# must come out exactly the same.
BEFORE = json.loads(
    '{"absence_fit": {}, "availability": "", "confidence": 52.0, "early_season": false, '
    '"edge": 1.6, "edge_sd": 0.214, "fair_line": 26.1, "games_current": 6, "lean": "OVER", '
    '"line": 24.5, "minutes": 35.2, "minutes_absence_factor": 1.01, "minutes_base": 34.8, '
    '"minutes_components": {"usage": 34.8}, "minutes_prev": 35.0, "minutes_role": "starter", '
    '"model_version": "2026.11.03-calibrated", "opp_absent_delta": 0.4, '
    '"opp_absent_out": ["X Guy"], "opponent": "BOS", "p_over": 0.6123, "p_side": 0.6123, '
    '"player": "Jalen Brunson", "position_defence": {}, "prior_season_only": false, '
    '"projection": 26.1, "projection_mean": 26.4, "prop": "pts", "qualified": true, '
    '"rotation": "starter", "team": "NYK", "tipoff": "2026-11-05T00:30Z"}')

NEW = ("confidence_framework", "p_under", "p_push", "conf_k", "p_hit",
       "role_flux")   # 2026.11.15-role-flux: "promotion" / "demotion" / ""


class Row(unittest.TestCase):
    def test_carries_what_the_board_ranks_by(self):
        out = pricedlines._row(scan_row())
        self.assertEqual(out["confidence_framework"], 66.0)
        self.assertEqual(out["edge_sd"], 0.214)
        self.assertEqual(out["p_under"], 0.3877)
        self.assertEqual(out["p_push"], 0.0)
        self.assertEqual(out["conf_k"], 0.2037)
        self.assertEqual(out["p_hit"], 0.5233)
        # The shown number stays the calibrated one.
        self.assertEqual(out["confidence"], 52.0)

    def test_every_field_it_carried_before_is_unchanged(self):
        out = pricedlines._row(scan_row())
        self.assertEqual(set(out) - set(BEFORE), set(NEW))
        for k, v in BEFORE.items():
            self.assertEqual(out[k], v, k)

    def test_the_scan_row_is_never_touched(self):
        r = scan_row()
        snap = copy.deepcopy(r)
        pricedlines._row(r)
        self.assertEqual(r, snap)

    def test_an_older_row_shape_records_none(self):
        r = scan_row()
        for k in ("confidence_framework", "p_push", "p_under", "conf_shadow"):
            r.pop(k)
        out = pricedlines._row(r)
        self.assertIsNone(out["confidence_framework"])
        self.assertIsNone(out["p_push"])
        self.assertIsNone(out["conf_k"])
        self.assertIsNone(out["p_hit"])
        self.assertEqual(out["p_under"], 0.3877)        # 1 - p_over, as p_side always used

    def test_an_under_lean_reads_its_own_side(self):
        out = pricedlines._row(scan_row(lean="UNDER", p_over=0.3, p_under=0.66, p_push=0.04))
        self.assertEqual(out["p_side"], 0.66)
        self.assertEqual(out["p_under"], 0.66)
        self.assertEqual(out["p_push"], 0.04)

    def test_the_shown_percent_is_reproducible_from_the_row(self):
        out = pricedlines._row(scan_row())
        p = calibration.calibrated_p(out["p_side"], out["p_push"], out["conf_k"])
        self.assertAlmostEqual(p, out["p_hit"], places=3)
        self.assertEqual(int(round(100 * p)), int(out["confidence"]))


class Store(unittest.TestCase):
    def setUp(self):
        self.cache = FakeCache()
        self.posts = []

        def post(url, json=None, headers=None, timeout=None, **kw):
            body = _wire(json)
            self.posts.append(body)
            assert url.endswith("/api/nba/priced"), url
            return _Resp({"written": nba_priced.record(body["book"], body["slate_date"], body["rows"])})

        self.p = self.cache.patches() + [
            mock.patch("requests.post", post),
            mock.patch.object(pricedlines, "API_BASE", "http://backend.invalid"),
            mock.patch.object(pricedlines, "ENABLED", True),
        ]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in reversed(self.p):
            p.stop()

    def test_stored_and_served(self):
        r = scan_row(tipoff=_tipoff())
        self.assertEqual(pricedlines.record([r], "prizepicks", "2026-11-04"), 1)
        served = nba_priced.rows(graded_only=False)
        self.assertEqual(len(served), 1)
        s = served[0]
        for k, v in (("confidence", 52.0), ("confidence_framework", 66.0), ("edge_sd", 0.214),
                     ("p_under", 0.3877), ("p_push", 0.0), ("conf_k", 0.2037), ("p_hit", 0.5233)):
            self.assertEqual(s[k], v, k)

    def test_record_leaves_the_board_rows_alone(self):
        rows = [scan_row(tipoff=_tipoff()), scan_row(player="Josh Hart", prop="reb", line=8.5,
                                                    tipoff=_tipoff())]
        snap = copy.deepcopy(rows)
        pricedlines.record(rows, "underdog", "2026-11-04")
        self.assertEqual(rows, snap)

    def test_a_line_stored_before_this_change_now_serves_its_edge_sd(self):
        # The shape the store held until now: _row sent edge_sd since
        # 2026-10-19, but there was no confidence_framework and rows()
        # dropped edge_sd. Nothing is invented for the missing fields.
        old = {k: v for k, v in pricedlines._row(scan_row()).items() if k not in NEW}
        old.update(book="prizepicks", slate_date="2026-11-03", status="graded", result="W",
                   actual=28.0)
        self.cache.cache_set(nba_priced._key("2026-11-03", "prizepicks", old["player"], old["prop"]), old)
        s = nba_priced.rows()[0]
        self.assertEqual(s["edge_sd"], 0.214)
        for k in NEW:
            self.assertNotIn(k, s)

    def test_a_served_row_reranks_and_requalifies_as_the_board_did(self):
        cases = [
            scan_row(tipoff=_tipoff()),                                              # clears the bar
            scan_row(player="Low Conf", confidence_framework=58, tipoff=_tipoff()),  # framework < 60
            scan_row(player="Thin Edge", edge_sd=0.05, tipoff=_tipoff()),            # edge < 0.10 sd
            scan_row(player="Combo Guy", prop="pra", line=40.5, confidence_framework=67,
                     edge_sd=0.25, tipoff=_tipoff()),                                # combo bar 68
            scan_row(player="Under Guy", lean="UNDER", p_over=0.35, p_under=0.65,
                     confidence=58, confidence_framework=71, edge_sd=0.4, tipoff=_tipoff()),
        ]
        pricedlines.record(cases, "prizepicks", "2026-11-04")
        served = {s["player"]: s for s in nba_priced.rows(graded_only=False)}
        self.assertEqual(len(served), len(cases))
        for r in cases:
            s = served[r["player"]]
            self.assertEqual(board._rank_key(s), board._rank_key(r), r["player"])
            self.assertEqual(board._passes(s), board._passes(r), r["player"])
        # And the order the board would post is the order the record rebuilds.
        live = [r["player"] for r in sorted(cases, key=board._rank_key)]
        rebuilt = [s["player"] for s in sorted(served.values(), key=board._rank_key)]
        self.assertEqual(rebuilt, live)
        # Without the framework number the rebuild would rank by the shown
        # calibrated % instead — which is why it is logged now.
        bare = [{k: v for k, v in s.items() if k != "confidence_framework"} for s in served.values()]
        self.assertNotEqual([s["player"] for s in sorted(bare, key=board._rank_key)], live)


def _wire(obj):
    return json.loads(json.dumps(obj))


if __name__ == "__main__":
    unittest.main()
