"""Tests for the NFL every-priced-line record and the NFL model version
(2026-10-25 — the NBA's FREEZE_LOG 35 and 20, for the NFL rebuild).

    cd backend && python -m unittest discover -s tests -v

Nothing here touches the network or Postgres: the backend's durable cache is
an in-memory dict, the bot's HTTP calls are answered by src/nfl_priced.py
directly (through a JSON round trip, as the wire would), and nflverse's weekly
stats are a small frame built below.
"""
import asyncio
import datetime as dt
import json
import logging
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd  # noqa: E402

from src import database, nfl_priced  # noqa: E402
from nfl import board, client, pricedlines, publish, recap, store, versions  # noqa: E402

V1 = "2026.10.25-nfl-v1"
CUR = versions.MODEL_VERSION


# ── fakes ────────────────────────────────────────────────────────────────────
class FakeCache:
    """src.database's durable cache and nfl_picks, in memory. Values go
    through JSON both ways, as they do in Postgres."""

    def __init__(self):
        self.rows, self.posted = {}, []

    def cache_get(self, key):
        v = self.rows.get(key)
        return json.loads(v) if v is not None else None

    def cache_set(self, key, value, ttl_seconds=None):
        self.rows[key] = json.dumps(value)
        return True

    def cache_values_with_prefix(self, prefix, limit=50000):
        return [json.loads(v) for k, v in self.rows.items() if k.startswith(prefix)][:limit]

    def nfl_picks(self, **kw):
        return list(self.posted)

    def stored(self):
        return {k: json.loads(v) for k, v in self.rows.items()}

    def patches(self):
        return [mock.patch.object(database, n, getattr(self, n)) for n in (
            "cache_get", "cache_set", "cache_values_with_prefix", "nfl_picks")]


class _Resp:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        return None

    def json(self):
        return self._data


class FakeBackend:
    """requests.post / requests.get for the bot, answered by the backend
    functions the routes call."""

    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    @staticmethod
    def _path(url):
        return "/" + url.split("://", 1)[-1].split("/", 1)[1]

    def post(self, url, json=None, headers=None, timeout=None, **kw):
        path = self._path(url)
        body = _wire(json)
        self.calls.append(("POST", path, body, dict(headers or {})))
        if self.fail:
            raise ConnectionError("backend down")
        if path == "/api/nfl/priced":
            return _Resp({"written": nfl_priced.record(body["book"], body["slate_date"], body["rows"])})
        if path == "/api/nfl/priced/grade":
            return _Resp({"written": nfl_priced.apply_grades(body["results"])})
        raise AssertionError(f"unexpected POST {path}")

    def get(self, url, params=None, headers=None, timeout=None, **kw):
        path = self._path(url)
        self.calls.append(("GET", path, params, dict(headers or {})))
        if self.fail:
            raise ConnectionError("backend down")
        if path == "/api/nfl/priced/pending":
            return _Resp(_wire({"rows": nfl_priced.pending()}))
        raise AssertionError(f"unexpected GET {path}")

    def posts(self, path):
        return [c for c in self.calls if c[0] == "POST" and c[1] == path]


class FakeClock:
    """A `time` module for src/nfl_priced only — the rest of the process keeps
    the real clock."""

    def __init__(self, t):
        self.t = t

    def time(self):
        return self.t


def _wire(obj):
    return json.loads(json.dumps(obj))


def _kickoff(days=2.0):
    """An ESPN-style UTC kickoff (`...Z`) `days` from now."""
    t = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=days)
    return t.strftime("%Y-%m-%dT%H:%MZ")


def _ts(kickoff):
    return dt.datetime.fromisoformat(kickoff.replace("Z", "+00:00")).timestamp()


def board_row(player="Win Guy", prop="receiving_yards", line=50.5, lean="OVER",
              p_over=0.6, team="KC", kickoff=None, qualified=True, **kw):
    """A row in nfl.board.scan_board's shape."""
    r = {"player": player, "prop": prop, "line": line, "lean": lean,
         "projection": 58.2, "projection_mean": 61.0, "fair_line": 58.2,
         "p_over": p_over, "p_under": round(1 - p_over, 4),
         "win_prob": p_over if lean == "OVER" else round(1 - p_over, 4),
         "edge": 7.7, "edge_sd": 0.31, "sd": 24.8, "window": "current season (6 g)",
         "prior_season_only": False, "script_applied": True, "team": team,
         "opponent": "DEN", "kickoff": _kickoff() if kickoff is None else kickoff,
         "game_id": "401772",
         "position": "WR", "book": "prizepicks", "qualified": qualified,
         "drivers": {"targets": 7.1, "catch_rate": 0.68, "yards_per_target": 8.2},
         "tendencies": {"def_man": 31.2, "def_cover_3": 30.4}}
    r.update(kw)
    return r


def stats_frame(week):
    """nflverse stats_player_week, the columns recap reads. Week `week` has
    KC and LA published; BUF is not; "No Team Guy" only has an earlier row."""
    cols = ["player_display_name", "player_name", "week", "team", "targets", "carries",
            "attempts", "receptions", "receiving_yards", "rushing_yards", "passing_yards"]
    rows = [
        ("Win Guy", "W.Guy", week, "KC", 8, 0, 0, 6, 70.0, 0.0, 0.0),
        ("Loss Guy", "L.Guy", week, "KC", 6, 0, 0, 4, 55.0, 0.0, 0.0),
        ("Push Guy", "P.Guy", week, "KC", 7, 0, 0, 5, 48.0, 0.0, 0.0),
        ("Zero Guy", "Z.Guy", week, "KC", 0, 0, 0, 0, 0.0, 0.0, 0.0),
        ("Rams Mate", "R.Mate", week, "LA", 5, 0, 0, 3, 30.0, 0.0, 0.0),
        ("No Team Guy", "N.Guy", week - 1, "KC", 4, 0, 0, 3, 33.0, 0.0, 0.0),
    ]
    return pd.DataFrame(rows, columns=cols)


def picks(week):
    """One play per rule, with the outcome recap.resolve gives it."""
    base = [
        # (player, prop, line, lean, team) -> expected (result, actual)
        (("Win Guy", "receiving_yards", 50.5, "OVER", "KC"), ("W", 70.0)),
        (("Loss Guy", "receiving_yards", 40.5, "UNDER", "KC"), ("L", 55.0)),
        (("Push Guy", "receptions", 5.0, "OVER", "KC"), ("PUSH", 5.0)),
        (("Zero Guy", "receiving_yards", 10.5, "UNDER", "KC"), ("VOID", None)),
        (("Inactive Guy", "receiving_yards", 30.5, "OVER", "KC"), ("VOID", None)),
        (("Waiting Guy", "rush_yards", 60.5, "OVER", "BUF"), (None, None)),
        (("Rams Guy", "receptions", 3.5, "OVER", "LAR"), ("VOID", None)),
        (("No Team Guy", "receiving_yards", 30.5, "OVER", ""), ("VOID", None)),
        (("Odd Prop Guy", "fantasy_score", 12.5, "OVER", "KC"), (None, None)),
    ]
    out = []
    for i, ((pl, prop, line, lean, team), exp) in enumerate(base, 1):
        out.append(({"id": i, "player": pl, "prop_type": prop, "line": line, "lean": lean,
                     "team": team, "week": week}, exp))
    return out


class _Base(unittest.TestCase):
    def setUp(self):
        self.cache, self.backend = FakeCache(), FakeBackend()
        self.p = self.cache.patches() + [
            mock.patch("requests.post", self.backend.post),
            mock.patch("requests.get", self.backend.get),
            mock.patch.object(pricedlines, "API_BASE", "http://backend.invalid"),
            mock.patch.object(pricedlines, "ENABLED", True),
            mock.patch.object(pricedlines, "_WARNED", set()),
        ]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in reversed(self.p):
            p.stop()

    def only_row(self):
        rows = list(self.cache.stored().values())
        self.assertEqual(len(rows), 1, rows)
        return rows[0]


# ── the version registry ─────────────────────────────────────────────────────
class Versions(unittest.TestCase):

    def test_first_tag_is_the_held_model(self):
        self.assertEqual(versions.tags()[0], V1)
        self.assertIn("FREEZE_LOG 63", versions.describe(V1))
        self.assertEqual(versions.index(V1), 0)
        self.assertIsNone(versions.previous(V1))
        self.assertEqual(versions.ladder()[0], V1)
        self.assertEqual(versions.ladder()[-1], CUR)

    def test_v3_is_current_and_switchable(self):
        # v3 live 2026-11-03 (FREEZE_LOG 82), the fixed v2 (key v2_fix); v4 live
        # 2026-11-15 (FREEZE_LOG 93), built on it (key v4_share).
        self.assertEqual(CUR, "2026.11.15-nfl-v4")
        self.assertEqual(versions.previous(), "2026.11.03-nfl-v3")
        self.assertEqual(versions.previous("2026.11.03-nfl-v3"), "2026.10.26-nfl-v2")
        self.assertTrue(versions.applies("v2") and versions.applies("v2_fix") and versions.applies("v4_share"))
        self.assertFalse(versions.applies("v2_fix", "2026.10.26-nfl-v2"))  # pricing AS v2: no fix
        self.assertFalse(versions.applies("v2", V1))   # a re-price as v1 turns v2 off

    def test_applies_like_the_nba(self):
        self.assertTrue(versions.applies("v1"))
        self.assertTrue(versions.applies("v1", V1))
        self.assertTrue(versions.applies("no-such-key"))   # a typo never switches a change off


# ── recording ────────────────────────────────────────────────────────────────
class Record(_Base):

    def test_record_shape(self):
        r = board_row()
        with mock.patch.dict(os.environ, {"BASELINE_SERVICE_TOKEN": "svc-test"}):
            n = pricedlines.record([r], "prizepicks", "ignored")
        self.assertEqual(n, 1)
        call = self.backend.posts("/api/nfl/priced")[0]
        self.assertEqual(call[3].get("X-Service-Token"), "svc-test")
        slate = str(board._et_date(r["kickoff"]))
        self.assertEqual(call[2]["slate_date"], slate)
        row = self.only_row()
        season, week = store.game_season_week(r, slate)
        expect = {
            "book": "prizepicks", "slate_date": slate, "player": "Win Guy", "team": "KC",
            "opponent": "DEN", "position": "WR", "prop_type": "receiving_yards", "line": 50.5,
            "lean": "OVER", "model_projection": 58.2, "projection_mean": 61.0, "fair_line": 58.2,
            "p_over": 0.6, "p_under": 0.4, "p_side": 0.6, "confidence": 0.6, "edge": 7.7,
            "edge_sd": 0.31, "qualified": True, "usage_window": "current season (6 g)",
            "prior_season_only": False, "script_applied": True, "game_id": "401772",
            "season": season, "week": week, "model_version": CUR, "status": "pending",
            "first_line": 50.5, "first_projection": 58.2, "first_lean": "OVER"}
        for k, v in expect.items():
            self.assertEqual(row.get(k), v, k)
        # The kickoff is stored with its zone, and the drivers are the SAME
        # document a posted pick stores.
        self.assertEqual(dt.datetime.fromisoformat(row["kickoff"]).timestamp(), _ts(r["kickoff"]))
        self.assertEqual(row["drivers"], store._drivers_json(r))
        d = json.loads(row["drivers"])
        self.assertEqual((d["targets"], d["projection_mean"], d["tendencies"]["def_man"]),
                         (7.1, 61.0, 31.2))
        self.assertIsNone(row.get("result"))
        self.assertTrue(row["first_priced_at"] and row["priced_at"])

    def test_every_row_qualified_or_not(self):
        rows = [board_row(qualified=True),
                board_row(player="Loss Guy", lean="UNDER", p_over=0.45, qualified=False),
                board_row(player="Push Guy", prop="receptions", line=5.0, qualified=False,
                          window="prior season only", prior_season_only=True)]
        self.assertEqual(pricedlines.record(rows, "underdog", "x"), 3)
        got = {r["player"]: r for r in self.cache.stored().values()}
        self.assertEqual({k: v["qualified"] for k, v in got.items()},
                         {"Win Guy": True, "Loss Guy": False, "Push Guy": False})
        self.assertEqual(got["Loss Guy"]["p_side"], 0.55)        # P(UNDER)
        self.assertTrue(got["Push Guy"]["prior_season_only"])
        self.assertEqual({r["book"] for r in got.values()}, {"underdog"})

    def test_later_scan_before_kickoff_replaces_and_keeps_the_first(self):
        k = _kickoff(3)
        pricedlines.record([board_row(kickoff=k)], "prizepicks", "x")
        first = self.only_row()
        pricedlines.record([board_row(kickoff=k, line=52.5, projection=55.0, lean="UNDER",
                                      p_over=0.42)], "prizepicks", "x")
        row = self.only_row()                                      # one key, upserted
        self.assertEqual((row["line"], row["model_projection"], row["lean"]), (52.5, 55.0, "UNDER"))
        self.assertEqual((row["first_line"], row["first_projection"], row["first_lean"]),
                         (50.5, 58.2, "OVER"))
        self.assertEqual(row["first_priced_at"], first["first_priced_at"])
        self.assertEqual(row["status"], "pending")

    def test_nothing_written_once_the_game_has_started(self):
        k = _kickoff(1)
        pricedlines.record([board_row(kickoff=k)], "prizepicks", "x")
        with mock.patch.object(nfl_priced, "time", FakeClock(_ts(k) + 60)):
            n = pricedlines.record([board_row(kickoff=k, line=60.5, projection=40.0)],
                                   "prizepicks", "x")
        self.assertEqual(n, 0)
        row = self.only_row()
        self.assertEqual((row["line"], row["model_projection"]), (50.5, 58.2))

    def test_a_game_already_started_is_never_recorded(self):
        n = pricedlines.record([board_row(kickoff=_kickoff(-0.05))], "prizepicks", "x")
        self.assertEqual(n, 0)
        self.assertEqual(self.cache.rows, {})

    def test_no_kickoff_and_a_past_game_day_is_refused(self):
        r = board_row(kickoff="")
        self.assertEqual(nfl_priced.record("prizepicks", "2026-09-13",
                                           [pricedlines._row(r, "2026-09-13")]), 0)

    def test_a_zoneless_kickoff_is_eastern_time(self):
        # games.csv (the schedule fallback) gives "13:00" meaning 1 PM ET. At
        # 10 AM ET the game has not started; read as UTC it would have.
        from zoneinfo import ZoneInfo
        day = (dt.datetime.now(ZoneInfo("America/New_York")) + dt.timedelta(days=5)).date()
        naive = f"{day}T13:00"
        ten_am = dt.datetime.combine(day, dt.time(10, 0), ZoneInfo("America/New_York")).timestamp()
        self.assertEqual(pricedlines._kickoff_utc(naive), dt.datetime.combine(
            day, dt.time(13, 0), ZoneInfo("America/New_York")).astimezone(dt.timezone.utc).isoformat())
        with mock.patch.object(nfl_priced, "time", FakeClock(ten_am)):
            self.assertEqual(nfl_priced.record("prizepicks", str(day), [
                dict(pricedlines._row(board_row(kickoff=naive), str(day)), kickoff=naive)]), 1)

    def test_a_settled_line_is_never_reopened(self):
        k = _kickoff(2)
        pricedlines.record([board_row(kickoff=k)], "prizepicks", "x")
        key = next(iter(self.cache.rows))
        self.assertEqual(nfl_priced.apply_grades([{"key": key, "result": "W", "result_value": 70.0}]), 1)
        self.assertEqual(pricedlines.record([board_row(kickoff=k, line=44.5)], "prizepicks", "x"), 0)
        row = self.only_row()
        self.assertEqual((row["status"], row["result"], row["line"]), ("graded", "W", 50.5))

    def test_rows_file_under_their_own_game_day(self):
        k1, k2 = _kickoff(1.5), _kickoff(4.5)
        pricedlines.record([board_row(kickoff=k1), board_row(player="Loss Guy", kickoff=k2),
                            board_row(player="Push Guy", kickoff="")], "prizepicks", "2031-01-05")
        slates = sorted(c[2]["slate_date"] for c in self.backend.posts("/api/nfl/priced"))
        self.assertEqual(slates, sorted([str(board._et_date(k1)), str(board._et_date(k2)),
                                         "2031-01-05"]))

    def test_chunked_never_cut(self):
        k = _kickoff(2)
        rows = [board_row(player=f"P{i}", kickoff=k) for i in range(5)]
        with mock.patch.object(pricedlines, "CHUNK", 2):
            self.assertEqual(pricedlines.record(rows, "prizepicks", "x"), 5)
        self.assertEqual(len(self.backend.posts("/api/nfl/priced")), 3)

    def test_model_version_from_the_row_else_the_build(self):
        k = _kickoff(2)
        pricedlines.record([board_row(kickoff=k),
                            board_row(player="Loss Guy", kickoff=k, model_version="2026.11.01-nfl-v2")],
                           "prizepicks", "x")
        got = {r["player"]: r["model_version"] for r in self.cache.stored().values()}
        self.assertEqual(got, {"Win Guy": CUR, "Loss Guy": "2026.11.01-nfl-v2"})

    def test_no_pre_filter_rows_records_nothing_and_says_so_once(self):
        with self.assertLogs("baseline.nfl.pricedlines", "WARNING") as cm:
            self.assertEqual(pricedlines.record(None, "prizepicks", "x"), 0)
            self.assertEqual(pricedlines.record(None, "prizepicks", "x"), 0)
        self.assertEqual(len(cm.output), 1)
        self.assertEqual(self.backend.calls, [])

    def test_a_backend_failure_costs_nothing(self):
        self.backend.fail = True
        self.assertEqual(pricedlines.record([board_row()], "prizepicks", "x"), 0)
        out = pricedlines.grade()
        self.assertIn("error", out)

    def test_disabled_records_nothing(self):
        with mock.patch.object(pricedlines, "ENABLED", False):
            self.assertEqual(pricedlines.record([board_row()], "prizepicks", "x"), 0)
        self.assertEqual(self.backend.calls, [])


# ── the week comes from the game, never the clock ────────────────────────────
class Weeks(unittest.TestCase):
    """THURSDAY 10/29 IS WEEK 8 AND WEDNESDAY 10/28 IS WEEK 7: the NFL week
    runs Thursday to Wednesday, so a TNF pick stamped from a Wednesday clock
    carried the previous week and recap matched the previous game."""

    def setUp(self):
        real_w, real_s = client.current_week, client.current_season
        # The clock (today=None) answers 99 / 1999, so any use of it shows.
        self.p = [mock.patch.object(client, "current_week",
                                    side_effect=lambda today=None: 99 if today is None else real_w(today)),
                  mock.patch.object(client, "current_season",
                                    side_effect=lambda today=None: 1999 if today is None else real_s(today))]
        for p in self.p:
            p.start()
        self.sent = []
        self.post = mock.patch.object(store, "_post", side_effect=lambda path, payload, **kw:
                                      self.sent.append((path, payload)) or {"written": len(payload["picks"])})
        self.post.start()

    def tearDown(self):
        self.post.stop()
        for p in reversed(self.p):
            p.stop()

    def test_the_wednesday_boundary(self):
        self.assertEqual(client.current_week(dt.date(2026, 10, 28)), 7)
        self.assertEqual(client.current_week(dt.date(2026, 10, 29)), 8)

    def test_posted_pick_takes_its_games_week(self):
        tnf = board_row(kickoff="2026-10-30T00:15Z")              # Thu 10/29 8:15 PM ET
        no_kick = board_row(player="Loss Guy", kickoff="")
        n = store.log_board([tnf, no_kick], "prizepicks", "2026-10-29", potd_player="Win Guy")
        self.assertEqual(n, 2)
        path, payload = self.sent[0]
        self.assertEqual(path, "/api/nfl/results/log")
        got = {p["player"]: (p["season"], p["week"]) for p in payload["picks"]}
        self.assertEqual(got, {"Win Guy": (2026, 8), "Loss Guy": (2026, 8)})

    def test_explicit_season_and_week_still_override(self):
        store.log_board([board_row(kickoff="2026-10-30T00:15Z")], "prizepicks", "2026-10-29",
                        season=2025, week=3)
        p = self.sent[0][1]["picks"][0]
        self.assertEqual((p["season"], p["week"]), (2025, 3))

    def test_posted_pick_carries_the_model_version(self):
        store.log_board([board_row(kickoff="2026-10-30T00:15Z"),
                         board_row(player="Loss Guy", kickoff="2026-10-30T00:15Z",
                                   model_version="2026.11.01-nfl-v2")], "prizepicks", "2026-10-29")
        got = {p["player"]: p["model_version"] for p in self.sent[0][1]["picks"]}
        self.assertEqual(got, {"Win Guy": CUR, "Loss Guy": "2026.11.01-nfl-v2"})

    def test_posted_pick_payload_otherwise_unchanged(self):
        r = board_row(kickoff="2026-10-30T00:15Z")
        store.log_board([r], "prizepicks", "2026-10-29", potd_player="Win Guy", shadow=False)
        p = self.sent[0][1]["picks"][0]
        self.assertEqual({k: p[k] for k in ("book", "slate_date", "player", "prop_type", "line",
                                            "model_projection", "lean", "confidence", "edge",
                                            "is_potd", "usage_window", "prior_season_only", "shadow")},
                         {"book": "prizepicks", "slate_date": "2026-10-29", "player": "Win Guy",
                          "prop_type": "receiving_yards", "line": 50.5, "model_projection": 58.2,
                          "lean": "OVER", "confidence": 0.6, "edge": 7.7, "is_potd": 1,
                          "usage_window": "current season (6 g)", "prior_season_only": 0, "shadow": 0})
        self.assertEqual(p["drivers"], store._drivers_json(r))

    def test_priced_line_takes_its_games_week(self):
        rec = pricedlines._row(board_row(kickoff="2026-10-30T00:15Z"), "2026-10-29")
        self.assertEqual((rec["season"], rec["week"]), (2026, 8))
        rec = pricedlines._row(board_row(kickoff=""), "2026-10-29")
        self.assertEqual((rec["season"], rec["week"]), (2026, 8))

    def test_january_is_last_seasons(self):
        rec = pricedlines._row(board_row(kickoff="2027-01-03T18:00Z"), "2027-01-03")
        self.assertEqual(rec["season"], 2026)


# ── grading: the posted record's rules ───────────────────────────────────────
class Settle(unittest.TestCase):
    WEEK = 6

    def test_each_rule(self):
        df = stats_frame(self.WEEK)
        for p, (res, actual) in picks(self.WEEK):
            got = pricedlines.settle(p, df)
            self.assertEqual(got[:2], (res, actual), p["player"])
        win = pricedlines.settle(picks(self.WEEK)[0][0], df)
        self.assertEqual(win[2], {"targets": 8.0, "carries": 0.0, "attempts": 0.0})

    def test_settle_matches_recap_resolve(self):
        """resolve() itself, on the same rows: every W / L / PUSH / VOID it
        commits, settle() returns; every pick it leaves pending, settle()
        leaves waiting."""
        df = stats_frame(self.WEEK)
        rows = [p for p, _ in picks(self.WEEK)]
        committed = {}
        with mock.patch.object(store, "available", return_value=True), \
                mock.patch.object(store, "pending", return_value=[dict(r) for r in rows]), \
                mock.patch.object(store, "update_result",
                                  side_effect=lambda i, res, v=None: committed.__setitem__(i, (res, v))), \
                mock.patch.object(client, "load", return_value=df):
            out = recap.resolve(commit=True)
        self.assertEqual(out["checked"], len(rows))
        for p in rows:
            res, actual, _ = pricedlines.settle(p, df)
            if res is None:
                self.assertNotIn(p["id"], committed, p["player"])
            else:
                self.assertEqual(committed.get(p["id"]), (res, actual), p["player"])
        self.assertEqual(out["pending"], sum(1 for p in rows if pricedlines.settle(p, df)[0] is None))

    def test_the_week_on_the_row_decides_the_game(self):
        df = stats_frame(self.WEEK)
        p = dict(picks(self.WEEK)[0][0], week=self.WEEK + 1)      # a week with no KC rows
        self.assertEqual(pricedlines.settle(p, df), (None, None, None))
        p = dict(p, week=None)
        self.assertEqual(pricedlines.settle(p, df, self.WEEK)[0], "W")   # resolve()'s fallback

    def test_fresh_stats_when_the_client_can_be_asked(self):
        seen = {}

        def load_with_max_age(dataset, season=None, ext="parquet", max_age=None):
            seen.update(dataset=dataset, season=season, max_age=max_age)
            return stats_frame(self.WEEK)

        def load_without(dataset, season=None, ext="parquet"):
            seen.update(dataset=dataset, season=season, max_age="n/a")
            return stats_frame(self.WEEK)

        with mock.patch.object(client, "load", load_with_max_age):
            pricedlines.load_frame(2026)
        self.assertEqual(seen, {"dataset": "stats_player_week", "season": 2026,
                                "max_age": pricedlines.GRADE_MAX_AGE})
        with mock.patch.object(client, "load", load_without):
            df, season = pricedlines.load_frame(2026)
        self.assertEqual((season, seen["max_age"], len(df)), (2026, "n/a", 6))


class Grade(_Base):
    """Record -> pending -> grade -> summary, end to end."""

    KICK = "2026-10-19T00:20Z"          # Sun 10/18 8:20 PM ET: week 6, a past game day

    def setUp(self):
        super().setUp()
        self.week = client.current_week(board._et_date(self.KICK))
        self.assertEqual(self.week, 6)
        rows = []
        for p, _ in picks(self.week):
            q = p["player"] in ("Win Guy", "Push Guy")
            pov = 0.6 if p["lean"] == "OVER" else 0.38
            rows.append(board_row(player=p["player"], prop=p["prop_type"], line=p["line"],
                                  lean=p["lean"], p_over=pov, team=p["team"], kickoff=self.KICK,
                                  qualified=q,
                                  projection_mean=36.0 if p["player"] == "Loss Guy" else 61.0))
        # Priced the evening before the game.
        with mock.patch.object(nfl_priced, "time", FakeClock(_ts(self.KICK) - 86400)):
            self.assertEqual(pricedlines.record(rows, "prizepicks", "2026-10-18"), len(rows))
        self.cache.posted = [{"slate_date": "2026-10-18", "book": "prizepicks",
                              "player": "Win Guy", "prop_type": "receiving_yards"}]

    def test_pending_carries_the_key_not_the_drivers(self):
        rows = nfl_priced.pending()
        self.assertEqual(len(rows), 9)
        self.assertTrue(all(r["key"].startswith("nflpp:2026-10-18:prizepicks:") for r in rows))
        self.assertTrue(all("drivers" not in r and r["week"] == 6 for r in rows))
        self.assertTrue(all("drivers" in r for r in self.cache.stored().values()))

    def test_grade_settles_by_the_records_rules(self):
        with mock.patch.object(client, "load", return_value=stats_frame(self.week)):
            out = pricedlines.grade()
        self.assertEqual(out, {"pending": 9, "graded": 3, "void": 4, "waiting": 2})
        got = {r["player"]: r for r in self.cache.stored().values()}
        self.assertEqual({k: (v["status"], v.get("result"), v.get("result_value"))
                          for k, v in got.items()}, {
            "Win Guy": ("graded", "W", 70.0), "Loss Guy": ("graded", "L", 55.0),
            "Push Guy": ("graded", "PUSH", 5.0), "Zero Guy": ("void", "VOID", None),
            "Inactive Guy": ("void", "VOID", None), "Rams Guy": ("void", "VOID", None),
            "No Team Guy": ("void", "VOID", None), "Waiting Guy": ("pending", None, None),
            "Odd Prop Guy": ("pending", None, None)})
        self.assertEqual(got["Win Guy"]["volume_actual"], {"targets": 8.0, "carries": 0.0,
                                                           "attempts": 0.0})
        # A second pass re-reads only what is still pending and changes nothing settled.
        with mock.patch.object(client, "load", return_value=stats_frame(self.week)):
            self.assertEqual(pricedlines.grade(), {"pending": 2, "graded": 0, "void": 0,
                                                   "waiting": 2})

    def test_nothing_published_waits(self):
        with mock.patch.object(client, "load", return_value=pd.DataFrame()):
            out = pricedlines.grade()
        self.assertEqual((out["waiting"], out["graded"], out["void"]), (9, 0, 0))
        self.assertEqual(self.backend.posts("/api/nfl/priced/grade"), [])

    def test_commit_false_writes_nothing(self):
        with mock.patch.object(client, "load", return_value=stats_frame(self.week)):
            out = pricedlines.grade(commit=False)
        self.assertEqual(out["graded"], 3)
        self.assertTrue(all(r["status"] == "pending" for r in self.cache.stored().values()))

    def test_summary_per_version(self):
        with mock.patch.object(client, "load", return_value=stats_frame(self.week)):
            pricedlines.grade()
        s = nfl_priced.summary()
        self.assertEqual(list(s["by_version"]), [CUR])
        v = s["by_version"][CUR]
        self.assertEqual(v["counts"], {"graded": 3, "void": 4, "pending": 2})
        ry = v["props"]["receiving_yards"]
        self.assertEqual((ry["graded"], ry["W"], ry["L"], ry["hit"]), (2, 1, 1, 0.5))
        self.assertEqual((ry["bias"], ry["mae"]), (14.0, 14.0))     # (70-61 + 55-36) / 2
        self.assertEqual(ry["qualified"], {"hit": 1.0, "n": 1})
        self.assertEqual(ry["not_qualified"], {"hit": 0.0, "n": 1})
        self.assertEqual(ry["posted"], {"hit": 1.0, "n": 1})
        self.assertEqual(ry["by_lean"]["OVER"], {"hit": 1.0, "n": 1, "bias": 9.0})
        self.assertEqual(ry["by_lean"]["UNDER"], {"hit": 0.0, "n": 1, "bias": 19.0})
        self.assertEqual(ry["by_confidence"], {"60-64": {"hit": 0.5, "n": 2}})
        ps = ry["p_side_vs_hit"]
        self.assertEqual((ps["n"], ps["mean_p_side"], ps["hit"]), (2, 0.61, 0.5))
        self.assertAlmostEqual(ps["brier"], ((0.6 - 1) ** 2 + 0.62 ** 2) / 2, places=4)
        self.assertGreater(ps["log_loss"], 0)
        rec = v["props"]["receptions"]
        self.assertEqual((rec["graded"], rec["push"], rec["hit"]), (1, 1, None))
        self.assertEqual(nfl_priced.summary("some-other-version")["by_version"], {})


# ── the website refresh hands over every priced row ──────────────────────────
class PublishHook(_Base):

    def setUp(self):
        super().setUp()
        self.day = board.slate_date()
        k1, k2 = _kickoff(1.5), _kickoff(4.5)
        self.all = [board_row(kickoff=k1, qualified=True),
                    board_row(player="Loss Guy", kickoff=k1, qualified=False),
                    board_row(player="Push Guy", kickoff=k2, qualified=False)]
        self.slates = {"Win Guy": str(board._et_date(k1)), "Loss Guy": str(board._et_date(k1)),
                       "Push Guy": str(board._et_date(k2))}
        self.published = []
        self.p2 = [mock.patch.object(publish, "publish", side_effect=lambda grp, book, slate:
                                     self.published.append((book, slate, len(grp))) or len(grp)),
                   mock.patch.object(publish, "publish_players", return_value=0),
                   mock.patch.object(publish, "_share", return_value=None)]
        for p in self.p2:
            p.start()

    def tearDown(self):
        for p in reversed(self.p2):
            p.stop()
        super().tearDown()

    def _scan(self, book, one_per_player=True, day=None, window_days=None, **kw):
        return [r for r in self.all if r["qualified"]]

    def test_refresh_records_every_priced_row(self):
        with mock.patch.object(board, "LAST_SCAN", {"prizepicks": {"all_rows": self.all}}, create=True), \
                mock.patch.object(board, "scan_board", side_effect=self._scan):
            out = publish.publish_upcoming(books=("prizepicks",), day=self.day, window_days=7)
        self.assertEqual(out, {"prizepicks": {self.slates["Win Guy"]: 1}})   # the site: qualified only
        got = {r["player"]: r for r in self.cache.stored().values()}
        self.assertEqual({k: (v["slate_date"], v["qualified"]) for k, v in got.items()},
                         {k: (self.slates[k], k == "Win Guy") for k in self.slates})

    def test_refresh_without_the_boards_rows_records_nothing(self):
        with mock.patch.object(board, "LAST_SCAN", None, create=True), \
                mock.patch.object(board, "scan_board", side_effect=self._scan), \
                self.assertLogs("baseline.nfl.pricedlines", "WARNING"):
            out = publish.publish_upcoming(books=("prizepicks",), day=self.day, window_days=7)
        self.assertEqual(out, {"prizepicks": {self.slates["Win Guy"]: 1}})   # the site still refreshes
        self.assertEqual(self.cache.rows, {})

    def test_all_rows_reads_last_scan(self):
        with mock.patch.object(board, "LAST_SCAN", {"underdog": {"all_rows": self.all}}, create=True):
            self.assertEqual(len(pricedlines.all_rows("underdog")), 3)
            self.assertIsNone(pricedlines.all_rows("prizepicks"))


# ── the routes: the NBA routes' auth model ───────────────────────────────────
class Routes(_Base):

    @classmethod
    def setUpClass(cls):
        # The FastAPI app; no startup hook runs on import. main.py calls
        # logging.basicConfig, so the root logger is put back as it was.
        import warnings
        root = logging.getLogger()
        handlers, level = list(root.handlers), root.level
        logging.disable(logging.INFO)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)   # FastAPI on_event
                import main  # noqa: E402
        finally:
            logging.disable(logging.NOTSET)
            root.handlers[:] = handlers
            root.setLevel(level)
        cls.main = main

    @staticmethod
    def req(path, headers=None, method="POST"):
        from starlette.requests import Request
        return Request({"type": "http", "method": method, "path": path, "query_string": b"",
                        "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]})

    def run_(self, coro):
        return asyncio.run(coro)

    def test_routes_registered(self):
        have = {(m, r.path) for r in self.main.app.routes for m in (getattr(r, "methods", None) or ())}
        for want in (("POST", "/api/nfl/priced"), ("GET", "/api/nfl/priced/pending"),
                     ("POST", "/api/nfl/priced/grade"), ("GET", "/api/admin/nfl_priced")):
            self.assertIn(want, have)

    def test_gate_classes_match_the_nba_routes(self):
        from src import gate
        for (m, nfl), nba in ((("POST", "/api/nfl/priced"), "/api/nba/priced"),
                              (("GET", "/api/nfl/priced/pending"), "/api/nba/priced/pending"),
                              (("POST", "/api/nfl/priced/grade"), "/api/nba/priced/grade"),
                              (("GET", "/api/admin/nfl_priced"), "/api/admin/nba_priced")):
            self.assertEqual(gate.classify(m, nfl), gate.classify(m, nba), nfl)

    def test_service_token_required(self):
        from fastapi import HTTPException
        m = self.main
        body = {"book": "prizepicks", "slate_date": "2031-01-05",
                "rows": [pricedlines._row(board_row(kickoff=_kickoff(2)), "2031-01-05")]}
        with mock.patch.dict(os.environ, {"BASELINE_SERVICE_TOKEN": "svc-test",
                                          "ADMIN_TOKEN": "adm-test"}):
            for coro in (lambda r: m.nfl_priced_record(r, body), m.nfl_priced_pending,
                         lambda r: m.nfl_priced_grade(r, {"results": []}), m.nfl_priced_summary):
                for hdr in ({}, {"X-Service-Token": "wrong"}):
                    with self.assertRaises(HTTPException) as cm:
                        self.run_(coro(self.req("/api/nfl/priced", hdr)))
                    self.assertEqual(cm.exception.status_code, 401)
            svc = self.req("/api/nfl/priced", {"X-Service-Token": "svc-test"})
            self.assertEqual(self.run_(m.nfl_priced_record(svc, body)), {"written": 1})
            self.assertEqual(self.run_(m.nfl_priced_pending(svc)), {"rows": []})   # a future game day
            key = next(iter(self.cache.rows))
            self.assertEqual(self.run_(m.nfl_priced_grade(
                svc, {"results": [{"key": key, "result": "VOID"}]})), {"written": 1})
            # The summary also opens to the admin token, as the NBA's does.
            adm = self.req("/api/admin/nfl_priced", {"X-Admin-Token": "adm-test"}, "GET")
            s = self.run_(m.nfl_priced_summary(adm, ""))
            self.assertEqual(s["by_version"][CUR]["counts"], {"void": 1})
            # The admin token is not a service token for the bot's routes.
            with self.assertRaises(HTTPException):
                self.run_(m.nfl_priced_pending(adm))


if __name__ == "__main__":
    unittest.main()
