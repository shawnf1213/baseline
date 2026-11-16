"""Tennis slip legs come from the posted list (operator 2026-11-16, FREEZE_LOG
98): "the fantasy was nowhere on the board and that slip shouldnt exist at
all". The list posts first with every prop; the legs are its own plays in list
order, one per match, Aces / Double Faults skipped — nothing off the list takes
a skipped play's place. Runs the bot's own helpers (discord-bot/bot.py)."""
import asyncio
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "discord-bot"))

import bot  # noqa: E402


def play(player, opponent, prop, lean, line, conf):
    return {"player": player, "opponent": opponent, "prop_type": prop, "lean": lean,
            "line": line, "confidence": conf}


def run(coro):
    return asyncio.run(coro)


def slips_for(ranked, list_ranked, star=None):
    lst = bot.tennis_board_list(ranked, star, list_ranked)
    return lst, bot.pair_slips(run(bot.tennis_slip_legs(lst, star)))


def names(slips):
    return [[f"{p['player']} {p['prop_type']}" for p in s] for s in slips]


class BoardOf1116(unittest.TestCase):
    """The 11/16 board's shape: the list pass kept Alcaraz's Aces (#1, 71%);
    the slips' pass, with Aces dropped, kept his Fantasy Score instead."""

    def setUp(self):
        self.aces = play("Carlos Alcaraz", "Opp A", "Aces", "UNDER", 8.5, 71)
        self.herrero = play("Alicia Herrero Linana", "Opp B", "Player Total Games Won", "OVER", 11.5, 61)
        self.labrana = play("Fernanda Labrana", "Opp C", "Player Total Games Won", "UNDER", 11.5, 60)
        self.basil = play("Nikoloz Basilashvili", "Opp D", "Fantasy Score", "OVER", 23, 60)
        self.fs = play("Carlos Alcaraz", "Opp A", "Fantasy Score", "UNDER", 24.5, 60)
        self.list_pass = [self.aces, self.herrero, self.labrana, self.basil]
        self.slips_pass = [self.herrero, self.labrana, self.basil, self.fs]

    def test_no_leg_off_the_list(self):
        lst, slips = slips_for(self.slips_pass, self.list_pass)
        self.assertEqual(lst, self.list_pass)
        for s in slips:
            for p in s:
                self.assertTrue(any(p is x for x in lst), p)
        self.assertNotIn(self.fs, [p for s in slips for p in s])

    def test_one_slip_that_day(self):
        _, slips = slips_for(self.slips_pass, self.list_pass)
        self.assertEqual(names(slips), [["Alicia Herrero Linana Player Total Games Won",
                                         "Fernanda Labrana Player Total Games Won"]])

    def test_aces_allowed_when_the_exclusion_is_cleared(self):
        # TENNIS_SLIP_EXCLUDE_PROPS="-": one pass, every prop, legs the list's top four.
        keep = bot.TENNIS_SLIP_EXCLUDE_PROPS
        try:
            bot.TENNIS_SLIP_EXCLUDE_PROPS = set()
            _, slips = slips_for(self.list_pass, None)
        finally:
            bot.TENNIS_SLIP_EXCLUDE_PROPS = keep
        self.assertEqual(names(slips), [["Carlos Alcaraz Aces", "Alicia Herrero Linana Player Total Games Won"],
                                        ["Fernanda Labrana Player Total Games Won",
                                         "Nikoloz Basilashvili Fantasy Score"]])


class LongerLists(unittest.TestCase):
    def test_a_skipped_ace_is_filled_by_the_next_list_play(self):
        a = play("A One", "X1", "Break Points Won", "UNDER", 2.5, 76)
        b = play("B Two", "X2", "Aces", "OVER", 6.5, 74)
        c = play("C Three", "X3", "Break Points Won", "UNDER", 3.5, 72)
        d = play("D Four", "X4", "Double Faults", "UNDER", 2.5, 70)
        e = play("E Five", "X5", "Fantasy Score", "UNDER", 21, 66)
        f = play("F Six", "X6", "Player Total Games Won", "OVER", 9.5, 64)
        lst, slips = slips_for([a, c, e, f], [a, b, c, d, e, f])
        self.assertEqual(names(slips), [["A One Break Points Won", "C Three Break Points Won"],
                                        ["E Five Fantasy Score", "F Six Player Total Games Won"]])
        self.assertTrue(all(any(p is x for x in lst) for s in slips for p in s))

    def test_star_leads_and_its_match_gives_no_second_leg(self):
        # The ⭐ comes from the slips' pass; the list pass kept the same player's Aces.
        star = play("S Star", "T Opp", "Fantasy Score", "UNDER", 22, 80)
        s_aces = play("S Star", "T Opp", "Aces", "UNDER", 7.5, 78)
        t_opp = play("T Opp", "S Star", "Player Total Games Won", "OVER", 10.5, 70)
        g = play("G", "Y1", "Break Points Won", "UNDER", 2.5, 70)
        h = play("H", "Y2", "Break Points Won", "UNDER", 2.5, 68)
        i = play("I", "Y3", "Break Points Won", "UNDER", 2.5, 66)
        lst, slips = slips_for([star, g, h, i], [s_aces, t_opp, g, h, i], star=star)
        self.assertIs(lst[0], star)
        self.assertEqual(names(slips), [["S Star Fantasy Score", "G Break Points Won"],
                                        ["H Break Points Won", "I Break Points Won"]])

    def test_list_cut_bounds_the_legs(self):
        rows = [play(f"P{k}", f"Q{k}", "Aces", "UNDER", 6.5, 80 - k) for k in range(12)]
        rows.append(play("Late", "Q99", "Break Points Won", "UNDER", 2.5, 60))
        lst, slips = slips_for(rows[-1:], rows)
        self.assertEqual(len(lst), bot.pick_of_day.MAX_RANKED_PLAYS)
        self.assertEqual(slips, [])          # the only non-Ace play is off the posted list


if __name__ == "__main__":
    unittest.main()
