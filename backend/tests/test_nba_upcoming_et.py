"""FREEZE_LOG 96: client.upcoming() walks the scoreboard from today's EASTERN
date. The servers run on UTC, so from 7 PM ET date.today() is tomorrow; the
walk skipped tonight's scoreboard and the 11/15 wave 4 (8 and 9 PM tips)
found no games to price."""
import datetime as dt
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nba import client  # noqa: E402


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


class UpcomingStartsOnEasternDate(unittest.TestCase):
    def _asked(self, utc_now, days=1):
        asked = []
        with mock.patch.object(client, "_dt", _clock(utc_now)), \
             mock.patch.object(client, "get_schedule",
                               side_effect=lambda d: asked.append(d) or []):
            client.upcoming(days=days)
        return asked

    def test_after_midnight_utc_still_reads_tonights_scoreboard(self):
        # 7:24 PM ET on Sunday 11/15 = 00:24 UTC Monday 11/16 (wave 4's post).
        asked = self._asked(dt.datetime(2026, 11, 16, 0, 24, tzinfo=dt.timezone.utc))
        self.assertEqual(asked, ["20261115", "20261116"])

    def test_afternoon_unchanged(self):
        asked = self._asked(dt.datetime(2026, 11, 15, 16, 0, tzinfo=dt.timezone.utc))
        self.assertEqual(asked, ["20261115", "20261116"])

    def test_summer_offset(self):
        # 8:30 PM EDT on 4/10 = 00:30 UTC 4/11: still the 4/10 scoreboard.
        asked = self._asked(dt.datetime(2027, 4, 11, 0, 30, tzinfo=dt.timezone.utc))
        self.assertEqual(asked[0], "20270410")

    def test_tonights_late_games_reach_the_slate(self):
        late = [{"game_id": "8", "state": "pre", "tipoff": "2026-11-16T01:00Z"},
                {"game_id": "9", "state": "pre", "tipoff": "2026-11-16T02:00Z"},
                {"game_id": "7", "state": "in", "tipoff": "2026-11-16T00:00Z"}]
        sched = {"20261115": late, "20261116": []}
        with mock.patch.object(client, "_dt", _clock(
                dt.datetime(2026, 11, 16, 0, 24, tzinfo=dt.timezone.utc))), \
             mock.patch.object(client, "get_schedule", side_effect=lambda d: sched.get(d, [])):
            got = client.upcoming(days=1)
        self.assertEqual([g["game_id"] for g in got], ["8", "9"])


if __name__ == "__main__":
    unittest.main()
