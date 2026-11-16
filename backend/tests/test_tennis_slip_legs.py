"""Tennis slip legs come from the posted list (operator 2026-11-16, FREEZE_LOG
98): "the fantasy was nowhere on the board and that slip shouldnt exist at
all". The list posts first; the legs are its own plays in list order, one per
match — nothing off the list takes a skipped play's place. Since FREEZE_LOG 99
("yes this switch is fine") nothing is skipped by default: Aces and Double
Faults are legs again, and TENNIS_SLIP_EXCLUDE_PROPS="Aces,Double Faults"
brings the exclusion back. Runs the bot's own helpers (discord-bot/bot.py)."""
import asyncio
import os
import sys
import unittest
from contextlib import contextmanager

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "discord-bot"))

import bot  # noqa: E402

ENTRY_80 = {"Aces", "Double Faults"}


@contextmanager
def excluding(props):
    keep = bot.TENNIS_SLIP_EXCLUDE_PROPS
    bot.TENNIS_SLIP_EXCLUDE_PROPS = set(props)
    try:
        yield
    finally:
        bot.TENNIS_SLIP_EXCLUDE_PROPS = keep


def play(player, opponent, prop, lean, line, conf):
    return {"player": player, "opponent": opponent, "prop_type": prop, "lean": lean,
            "line": line, "confidence": conf}


def slips_for(ranked, list_ranked, star=None):
    lst = bot.tennis_board_list(ranked, star, list_ranked)
    return lst, bot.pair_slips(asyncio.run(bot.tennis_slip_legs(lst, star)))


def names(slips):
    return [[f"{p['player']} {p['prop_type']}" for p in s] for s in slips]


class Default(unittest.TestCase):
    def test_code_default_excludes_nothing(self):
        # The module-level value, as Railway runs it (the switch is unset there).
        if os.getenv("TENNIS_SLIP_EXCLUDE_PROPS") is None:
            self.assertEqual(bot.TENNIS_SLIP_EXCLUDE_PROPS, set())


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

    def test_aces_allowed_one_pass_top_four(self):
        # FREEZE_LOG 99: one pass, every prop — the legs are the list's top four.
        with excluding(set()):
            lst, slips = slips_for(self.list_pass, None)
        self.assertEqual(lst, self.list_pass)
        self.assertEqual(names(slips), [["Carlos Alcaraz Aces", "Alicia Herrero Linana Player Total Games Won"],
                                        ["Fernanda Labrana Player Total Games Won",
                                         "Nikoloz Basilashvili Fantasy Score"]])

    def test_entry_80_no_leg_off_the_list(self):
        with excluding(ENTRY_80):
            lst, slips = slips_for(self.slips_pass, self.list_pass)
        self.assertEqual(lst, self.list_pass)
        for s in slips:
            for p in s:
                self.assertTrue(any(p is x for x in lst), p)
        self.assertNotIn(self.fs, [p for s in slips for p in s])

    def test_entry_80_one_slip_that_day(self):
        with excluding(ENTRY_80):
            _, slips = slips_for(self.slips_pass, self.list_pass)
        self.assertEqual(names(slips), [["Alicia Herrero Linana Player Total Games Won",
                                         "Fernanda Labrana Player Total Games Won"]])


class LongerLists(unittest.TestCase):
    def setUp(self):
        self.a = play("A One", "X1", "Break Points Won", "UNDER", 2.5, 76)
        self.b = play("B Two", "X2", "Aces", "OVER", 6.5, 74)
        self.c = play("C Three", "X3", "Break Points Won", "UNDER", 3.5, 72)
        self.d = play("D Four", "X4", "Double Faults", "UNDER", 2.5, 70)
        self.e = play("E Five", "X5", "Fantasy Score", "UNDER", 21, 66)
        self.f = play("F Six", "X6", "Player Total Games Won", "OVER", 9.5, 64)

    def test_aces_and_double_faults_are_legs_by_default(self):
        with excluding(set()):
            _, slips = slips_for([self.a, self.b, self.c, self.d, self.e, self.f], None)
        self.assertEqual(names(slips), [["A One Break Points Won", "B Two Aces"],
                                        ["C Three Break Points Won", "D Four Double Faults"]])

    def test_entry_80_skipped_ace_is_filled_by_the_next_list_play(self):
        with excluding(ENTRY_80):
            lst, slips = slips_for([self.a, self.c, self.e, self.f],
                                   [self.a, self.b, self.c, self.d, self.e, self.f])
        self.assertEqual(names(slips), [["A One Break Points Won", "C Three Break Points Won"],
                                        ["E Five Fantasy Score", "F Six Player Total Games Won"]])
        self.assertTrue(all(any(p is x for x in lst) for s in slips for p in s))

    def test_star_leads_and_its_match_gives_no_second_leg(self):
        star = play("S Star", "T Opp", "Fantasy Score", "UNDER", 22, 80)
        s_aces = play("S Star", "T Opp", "Aces", "UNDER", 7.5, 78)
        t_opp = play("T Opp", "S Star", "Player Total Games Won", "OVER", 10.5, 70)
        g = play("G", "Y1", "Break Points Won", "UNDER", 2.5, 70)
        h = play("H", "Y2", "Break Points Won", "UNDER", 2.5, 68)
        i = play("I", "Y3", "Break Points Won", "UNDER", 2.5, 66)
        for ex in (set(), ENTRY_80):
            with excluding(ex):
                lst, slips = slips_for([star, g, h, i], [s_aces, t_opp, g, h, i], star=star)
            self.assertIs(lst[0], star)
            self.assertEqual(names(slips), [["S Star Fantasy Score", "G Break Points Won"],
                                            ["H Break Points Won", "I Break Points Won"]])

    def test_list_cut_bounds_the_legs(self):
        rows = [play(f"P{k}", f"Q{k}", "Aces", "UNDER", 6.5, 80 - k) for k in range(12)]
        rows.append(play("Late", "Q99", "Break Points Won", "UNDER", 2.5, 60))
        with excluding(ENTRY_80):
            lst, slips = slips_for(rows[-1:], rows)
        self.assertEqual(len(lst), bot.pick_of_day.MAX_RANKED_PLAYS)
        self.assertEqual(slips, [])          # the only non-Ace play is off the posted list


class StarNeverDoubleFaults(unittest.TestCase):
    """Operator 2026-11-16 (FREEZE_LOG 99): "double faults should never hold a
    potd" — a Double Faults play is a list play and a slip leg, never the ⭐."""

    def test_double_faults_never_star_eligible(self):
        P = bot.pick_of_day
        self.assertIn("Double Faults", P.POD_STAR_EXCLUDE_PROPS)
        self.assertFalse(P._star_eligible(play("D", "E", "Double Faults", "UNDER", 2.5, 95)))
        self.assertTrue(P._star_eligible(play("A", "B", "Aces", "UNDER", 8.5, 80)))
        self.assertFalse(P._star_eligible(play("A", "B", "Aces", "UNDER", 8.5, 79)))

    def test_double_faults_at_the_top_passes_the_star_on(self):
        df = play("D Fault", "E1", "Double Faults", "UNDER", 2.5, 90)
        ace = play("A Ace", "E2", "Aces", "UNDER", 8.5, 82)
        ordered, has_star = bot.pick_of_day._promote_star([df, ace])
        self.assertTrue(has_star)
        self.assertIs(ordered[0], ace)
        self.assertIn(df, ordered)                 # still on the list

    def test_double_faults_alone_gives_no_star(self):
        df = play("D Fault", "E1", "Double Faults", "UNDER", 2.5, 90)
        fs = play("F Score", "E2", "Fantasy Score", "UNDER", 21, 70)
        ordered, has_star = bot.pick_of_day._promote_star([df, fs])
        self.assertFalse(has_star)
        self.assertIs(ordered[0], fs)              # DF never leads the board either
        with excluding(set()):
            _, slips = slips_for(ordered, None)
        self.assertEqual(names(slips), [["F Score Fantasy Score", "D Fault Double Faults"]])


if __name__ == "__main__":
    unittest.main()
