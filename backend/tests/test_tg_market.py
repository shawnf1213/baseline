"""FREEZE_LOG 118 — Total Games against the sharp books (forward-test logger).

Run: cd backend && python -m unittest discover -s tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import tg_market as T  # noqa: E402


def _game(home, away, line, p_over, books=("pinnacle",)):
    return {"home": home, "away": away, "markets": {"total": {
        "line": line, "books": {b: {"line": line, "over": -110, "under": -110} for b in books},
        "fair": ({"over": p_over, "under": 1 - p_over, "from": list(books)} if p_over is not None else None)}}}


class SharpRead(unittest.TestCase):

    def test_same_line_is_the_sharp_price(self):
        rd = T.sharp_read("Tristan Schoolkate", "Blake Ellis", 22.5,
                          [_game("Blake Ellis", "Tristan Schoolkate", 22.5, 0.47)])
        self.assertEqual(rd["sharp_line"], 22.5)
        self.assertAlmostEqual(rd["p_over_pp_line"], 0.47, places=3)

    def test_moves_with_the_line(self):
        g = [_game("A Player", "B Player", 22.5, 0.50)]
        lower = T.sharp_read("A Player", "B Player", 20.5, g)["p_over_pp_line"]
        higher = T.sharp_read("A Player", "B Player", 24.5, g)["p_over_pp_line"]
        self.assertGreater(lower, 0.5)
        self.assertLess(higher, 0.5)
        self.assertAlmostEqual(lower, 1 - higher, places=4)          # symmetric around the sharp total
        self.assertAlmostEqual(lower, 0.6716, places=3)              # two games at sd 4.5

    def test_no_match_or_no_price(self):
        g = [_game("A Player", "B Player", 22.5, None)]
        self.assertIsNone(T.sharp_read("C Player", "B Player", 22.5, g))
        rd = T.sharp_read("B Player", "A Player", 22.5, g)
        self.assertIsNone(rd["p_over_pp_line"])
        self.assertIsNone(T.sharp_read("A Player", "B Player", None, g))


if __name__ == "__main__":
    unittest.main()
