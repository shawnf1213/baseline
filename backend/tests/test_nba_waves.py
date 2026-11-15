"""NBA wave posting (operator 2026-11-15): the day's games in tip-off groups,
each posted before its first tip; one ⭐ per book per day; each wave posted as
slips, at most two a wave (or, with NBA_WAVE_SLIPS=0, the day's slip cap across
waves); a wave already in the record is not posted again. Pure helpers in
discord-bot/nba_waves.py."""
import datetime as dt
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "discord-bot"))

import nba_waves as nw  # noqa: E402

# Sunday 2026-11-15's real schedule (ESPN, UTC tip-offs).
SUNDAY = [
    {"game_id": "1", "tipoff": "2026-11-15T18:00Z"},   # IND @ PHI  1 PM ET
    {"game_id": "2", "tipoff": "2026-11-15T21:00Z"},   # LAL @ PHX  4 PM
    {"game_id": "3", "tipoff": "2026-11-15T21:30Z"},   # CHA @ LAC  4:30
    {"game_id": "4", "tipoff": "2026-11-15T22:00Z"},   # SA @ UTAH  5 PM
    {"game_id": "5", "tipoff": "2026-11-15T23:00Z"},   # DAL @ BOS  6 PM
    {"game_id": "6", "tipoff": "2026-11-15T23:00Z"},   # NY @ TOR   6 PM
    {"game_id": "7", "tipoff": "2026-11-16T00:00Z"},   # HOU @ WSH  7 PM
    {"game_id": "8", "tipoff": "2026-11-16T01:00Z"},   # ATL @ MIL  8 PM
    {"game_id": "9", "tipoff": "2026-11-16T02:00Z"},   # OKC @ SAC  9 PM
]


def utc(s):
    return nw.parse_tip(s)


class Plan(unittest.TestCase):
    def test_sunday_groups(self):
        p = nw.plan(SUNDAY, 60)
        self.assertEqual([w["game_ids"] for w in p["waves"]],
                         [["1"], ["2", "3", "4"], ["5", "6", "7"], ["8", "9"]])
        self.assertEqual(p["potd"], 1)                         # most games, the earlier of the tie
        self.assertEqual(p["waves"][0]["label"], "1 PM ET tip")
        self.assertEqual(p["waves"][1]["label"], "4 PM–5 PM ET tips (3 games)")

    def test_a_weekday(self):
        wk = [{"game_id": str(i), "tipoff": t} for i, t in enumerate(
            ["2026-11-17T00:00Z", "2026-11-17T00:00Z", "2026-11-17T00:30Z", "2026-11-17T00:30Z",
             "2026-11-17T01:00Z", "2026-11-17T03:00Z", "2026-11-17T03:30Z"])]
        p = nw.plan(wk, 60)
        self.assertEqual([len(w["game_ids"]) for w in p["waves"]], [5, 2])
        self.assertEqual(p["potd"], 0)

    def test_junk_and_preseason_left_out(self):
        p = nw.plan([{"game_id": "1", "tipoff": "nonsense"}, {"game_id": "", "tipoff": "2026-11-15T18:00Z"},
                     {"game_id": "3", "tipoff": "2026-11-15T18:00Z", "preseason": True}, None], 60)
        self.assertEqual(p, {"waves": [], "potd": None})


class Due(unittest.TestCase):
    P = nw.plan(SUNDAY, 60)

    def test_window(self):
        self.assertEqual(nw.due(self.P, utc("2026-11-15T17:19Z"), set(), 40), [])
        self.assertEqual([w["id"] for w in nw.due(self.P, utc("2026-11-15T17:20Z"), set(), 40)], [0])
        self.assertEqual([w["id"] for w in nw.due(self.P, utc("2026-11-15T17:59Z"), set(), 40)], [0])
        self.assertEqual(nw.due(self.P, utc("2026-11-15T18:00Z"), set(), 40), [])   # tipped: too late
        self.assertEqual([w["id"] for w in nw.due(self.P, utc("2026-11-15T20:25Z"), set(), 40)], [1])

    def test_done_is_not_repeated(self):
        self.assertEqual(nw.due(self.P, utc("2026-11-15T17:30Z"), {0}, 40), [])


class OneStarADay(unittest.TestCase):
    P = nw.plan(SUNDAY, 60)

    def test_only_the_potd_wave_or_later(self):
        w = self.P["waves"]
        self.assertFalse(nw.star_allowed(self.P, w[0], False))   # before the most-games wave
        self.assertTrue(nw.star_allowed(self.P, w[1], False))
        self.assertTrue(nw.star_allowed(self.P, w[2], False))    # when wave 2 had no ⭐-grade play
        self.assertFalse(nw.star_allowed(self.P, w[2], True))    # one has posted: never another
        self.assertFalse(nw.star_allowed({"waves": [], "potd": None}, w[1], False))


class SlipsPerWave(unittest.TestCase):
    """Operator 2026-11-15: "i want waves going forward to be posted in slips,
    with a max of 2 slips per wave"."""

    def test_pairs_capped_at_two(self):
        legs = ["star", "b", "c", "d", "e", "f"]
        self.assertEqual(nw.wave_slips(legs, 2), [["star", "b"], ["c", "d"]])
        self.assertEqual(nw.wave_slips(legs[:4], 2), [["star", "b"], ["c", "d"]])

    def test_short_waves(self):
        self.assertEqual(nw.wave_slips(["a", "b", "c"], 2), [["a", "b"]])   # 3 games: one slip
        self.assertEqual(nw.wave_slips(["a", "b"], 2), [["a", "b"]])        # 2 games: one slip
        self.assertEqual(nw.wave_slips(["a"], 2), [])                       # 1 game: no slip
        self.assertEqual(nw.wave_slips([], 2), [])
        self.assertEqual(nw.wave_slips(None, 2), [])

    def test_cap_is_the_setting(self):
        self.assertEqual(nw.wave_slips(["a", "b", "c", "d"], 1), [["a", "b"]])


class AlreadyPosted(unittest.TestCase):
    """A restart inside a wave's window must not post the wave twice."""
    WAVE = {"id": 2, "game_ids": ["5", "6"]}
    ROWS = [{"game_id": "5", "team": "DAL", "opponent": "BOS"},
            {"game_id": "6", "team": "TOR", "opponent": "NYK"},
            {"game_id": "8", "team": "MIL", "opponent": "ATL"}]

    def test_teams_from_the_scan(self):
        self.assertEqual(nw.wave_teams(self.ROWS, self.WAVE), {"DAL", "BOS", "TOR", "NYK"})

    def test_record_on_its_games(self):
        self.assertTrue(nw.already_posted([{"team": "NYK"}], self.ROWS, self.WAVE))
        self.assertFalse(nw.already_posted([{"team": "MIL"}], self.ROWS, self.WAVE))   # another wave
        self.assertFalse(nw.already_posted([], self.ROWS, self.WAVE))
        self.assertFalse(nw.already_posted([{"team": "NYK"}], [], self.WAVE))          # no scan rows


class StarSlipLabel(unittest.TestCase):
    """The ⭐ slip reads "⭐ Slip" in the recap even after an earlier wave's slips."""

    def test_star_slip_after_another_wave(self):
        sys.path.insert(0, os.path.dirname(HERE))
        import slipview as sv
        rows = [
            {"id": 1, "player": "A", "generated_at": "2026-11-16T17:25:00+00:00"},
            {"id": 2, "player": "B", "generated_at": "2026-11-16T17:25:00+00:00"},
            {"id": 3, "player": "S", "is_star": 1, "generated_at": "2026-11-16T20:25:00+00:00"},
            {"id": 4, "player": "C", "generated_at": "2026-11-16T20:25:00+00:00"},
            {"id": 5, "player": "D", "generated_at": "2026-11-16T20:25:00+00:00"},
            {"id": 6, "player": "E", "generated_at": "2026-11-16T20:25:00+00:00"},
        ]
        self.assertEqual([lbl for lbl, _ in sv.groups(rows)], ["Slip 1", "⭐ Slip", "Slip 3"])


class SlipCap(unittest.TestCase):
    def test_counts(self):
        self.assertEqual(nw.slips_left(0, 2), 2)
        self.assertEqual(nw.slips_left(2, 2), 1)      # one slip's two legs logged
        self.assertEqual(nw.slips_left(4, 2), 0)
        self.assertEqual(nw.slips_left(0, 2, held=2), 0)   # this process posted two, record lags
        self.assertEqual(nw.slips_left(1, 2), 1)      # an odd leg rounds up


if __name__ == "__main__":
    unittest.main()
