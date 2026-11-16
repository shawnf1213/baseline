"""FREEZE_LOG 97: nfl.client._upcoming_week walks the scoreboard from today's
EASTERN date. The servers run on UTC, so from 7 PM ET date.today() is
tomorrow; on 11/15 the walk skipped Sunday's scoreboard from 7 PM and the
8:20 PM game left the website board an hour before kickoff."""
import datetime as dt
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nfl import client  # noqa: E402


def _clock(utc_now):
    """A server clock on UTC, as on Railway: date.today() is the UTC date."""
    class _DT(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return utc_now.astimezone(tz) if tz else utc_now.replace(tzinfo=None)

    class _D(dt.date):
        @classmethod
        def today(cls):
            return utc_now.date()
    return types.SimpleNamespace(datetime=_DT, date=_D,
                                 timedelta=dt.timedelta, timezone=dt.timezone)


SUNDAY_NIGHT = dt.datetime(2026, 11, 16, 0, 20, tzinfo=dt.timezone.utc)  # 7:20 PM ET 11/15


class UpcomingWeekStartsOnEasternDate(unittest.TestCase):
    def _walk(self, utc_now, sched=None, days=1):
        asked = []

        def fake(d):
            asked.append(d)
            return (sched or {}).get(d, [])
        with mock.patch.object(client, "_dt", _clock(utc_now)), \
             mock.patch.object(client, "get_schedule", side_effect=fake), \
             mock.patch.object(client, "schedule_from_games_csv", return_value=[]) as csv:
            got = client._upcoming_week(days)
        return asked, got, csv

    def test_sunday_night_still_reads_sundays_scoreboard(self):
        asked, _, _ = self._walk(SUNDAY_NIGHT)
        self.assertEqual(asked, ["20261115", "20261116"])

    def test_afternoon_unchanged(self):
        asked, _, _ = self._walk(dt.datetime(2026, 11, 15, 18, 0, tzinfo=dt.timezone.utc))
        self.assertEqual(asked, ["20261115", "20261116"])

    def test_summer_offset(self):
        # 8:30 PM EDT Sunday 9/13 = 00:30 UTC 9/14: still Sunday's scoreboard.
        asked, _, _ = self._walk(dt.datetime(2026, 9, 14, 0, 30, tzinfo=dt.timezone.utc))
        self.assertEqual(asked[0], "20260913")

    def test_tonights_game_stays_on_the_slate(self):
        sched = {"20261115": [
            {"game_id": "snf", "state": "pre", "kickoff": "2026-11-16T01:20Z"},
            {"game_id": "late", "state": "post", "kickoff": "2026-11-15T21:25Z"}],
            "20261116": [{"game_id": "mnf", "state": "pre", "kickoff": "2026-11-17T01:15Z"}]}
        _, got, _ = self._walk(SUNDAY_NIGHT, sched)
        self.assertEqual([g["game_id"] for g in got], ["snf", "mnf"])

    def test_fallback_window_starts_on_the_eastern_date(self):
        _, _, csv = self._walk(SUNDAY_NIGHT, days=8)
        start, end = csv.call_args[0]
        self.assertEqual((start, end), (dt.date(2026, 11, 15), dt.date(2026, 11, 23)))


if __name__ == "__main__":
    unittest.main()
