"""Hit rates (operator 2026-11-03): the L10 list, the player graph's data and
the "🔥 Hit Rates" embed builder.

    cd backend && python -m unittest tests.test_hitrate -v

Offline: no network, no Postgres. Game logs, snap counts, the defence tables
and the board are small frames and dicts built below and patched in.
"""
import datetime as dt
import os
import sys
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "discord-bot"))

# The tennis adapter reaches the Sofascore client, which imports streamlit;
# main.py installs this same stand-in before any src import.
if "streamlit" not in sys.modules:
    class _SessionState(dict):
        def __getattr__(self, key):
            return self.get(key)

        def __setattr__(self, key, value):
            self[key] = value
    _st = types.ModuleType("streamlit")
    _st.session_state = _SessionState()
    _st.spinner = lambda *a, **kw: __import__("contextlib").nullcontext()
    sys.modules["streamlit"] = _st
    sys.modules["streamlit.runtime"] = types.ModuleType("streamlit.runtime")

import pandas as pd  # noqa: E402

from core import hitrate as H  # noqa: E402
from nba import hitrate as NH, client as nba_client, queries as nba_queries  # noqa: E402
from nfl import hitrate as FH, client as nfl_client  # noqa: E402
from src import hitrate as SH  # noqa: E402
import hitrates as EMB  # noqa: E402  (discord-bot/hitrates.py)


# ── core ─────────────────────────────────────────────────────────────────────
class Core(unittest.TestCase):

    def test_summarize_newest_first_and_push(self):
        s = H.summarize([30, 20, 25.5, 25, None, "x", 40], 25.5, 10)
        self.assertEqual(s["strip"], [1, 0, None, 0, 1])      # None and "x" dropped
        self.assertEqual((s["hit"], s["n"], s["pct"]), (2, 5, 40))
        self.assertEqual(s["avg"], 28.1)

    def test_summarize_window_and_no_line(self):
        self.assertEqual(H.summarize(list(range(20)), 4.5, 5)["strip"], [0, 0, 0, 0, 0])
        s = H.summarize([1, 2, 3], None)
        self.assertEqual((s["strip"], s["hit"], s["pct"], s["avg"]), ([], None, None, 2.0))
        self.assertEqual(H.summarize([], 3.5)["n"], 0)

    def test_grades_in_fifths(self):
        got = {r: H.grade_for_rank(r, 30) for r in range(1, 31)}
        self.assertEqual([r for r, g in got.items() if g == "A"], list(range(25, 31)))
        self.assertEqual([r for r, g in got.items() if g == "F"], list(range(1, 7)))
        self.assertEqual([r for r, g in got.items() if g == "C"], list(range(13, 19)))
        g32 = {r: H.grade_for_rank(r, 32) for r in range(1, 33)}
        self.assertEqual([r for r, g in g32.items() if g == "A"], list(range(26, 33)))
        self.assertEqual([r for r, g in g32.items() if g == "F"], list(range(1, 8)))
        for bad in ((0, 30), (31, 30), (None, 30), (1, 1)):
            self.assertIsNone(H.grade_for_rank(*bad))

    def test_rank_map_direction_and_ties(self):
        self.assertEqual(H.rank_map({"a": 1.1, "b": 0.9, "c": None, "d": 1.0}),
                         {"b": 1, "d": 2, "a": 3})
        self.assertEqual(H.rank_map({"a": 1.1, "b": 0.9}, tough_low=False), {"a": 1, "b": 2})
        self.assertEqual(H.rank_map({"y": 1.0, "x": 1.0}), {"x": 1, "y": 2})

    def test_tone_and_chip(self):
        self.assertEqual([H.tone_for_rank(r, 30) for r in (1, 10, 15, 21, 30)],
                         ["tough", "tough", "neutral", "soft", "soft"])
        c = H.chip("pace", "Pace", 29, 30, value="2nd fastest")
        self.assertEqual((c["rank"], c["of"], c["tone"], c["value"]), (29, 30, "soft", "2nd fastest"))

    def test_role_floor(self):
        self.assertEqual(H.role_floor([34, 36, 33, 35, 30, 12]), 28.0)   # 0.85 x median 33.5
        self.assertIsNone(H.role_floor([30, 31]))
        self.assertEqual(H.median([3, 1, 2, 4]), 2.5)

    def test_memo(self):
        m = H.Memo(60)
        self.assertIsNone(m.get("k"))
        m.put("k", {"v": 1})
        self.assertEqual(m.get("k"), {"v": 1})
        m.ttl = 0
        self.assertIsNone(m.get("k"))


# ── NBA ──────────────────────────────────────────────────────────────────────
def _nba_frame(rows, season_year):
    cols = ["player_name", "team_abbreviation", "game_id", "game_date", "matchup", "wl",
            "min", "pts", "reb", "ast", "fg3m", "nba_fantasy_pts"]
    df = pd.DataFrame(rows, columns=cols)
    df["game_date"] = pd.to_datetime(df["game_date"])
    df["season_year"] = season_year
    df["_key"] = df["player_name"].map(nba_client._norm_name)
    return df


def nba_frames():
    cur = _nba_frame([
        ("Guard One", "LAL", "g5", "2026-11-02", "LAL vs. MIA", "W", 35, 30, 5, 8, 3, 50.0),
        ("Guard One", "LAL", "g4", "2026-10-31", "LAL @ BOS", "L", 34, 22, 4, 6, 2, 40.0),
        ("Guard One", "LAL", "g3", "2026-10-29", "LAL vs. MIA", "W", 0, 0, 0, 0, 0, 0.0),   # DNP
        ("Guard One", "LAL", "g2", "2026-10-27", "LAL @ PHX", "W", 33, 28, 6, 7, 4, 47.0),
        ("Other Guy", "BOS", "g4", "2026-10-31", "BOS vs. LAL", "W", 30, 12, 9, 2, 0, 30.0),
    ], "2026-27")
    prev = _nba_frame([
        ("Guard One", "LAL", "p2", "2026-04-10", "LAL vs. MIA", "W", 36, 31, 3, 9, 5, 52.0),
        ("Guard One", "LAL", "p1", "2026-04-08", "LAL @ DEN", "L", 32, 18, 7, 5, 1, 36.0),
    ], "2025-26")
    return [cur, prev]


class Nba(unittest.TestCase):

    def setUp(self):
        NH._memo.update(at=0.0, idx={})
        self.p = [mock.patch.object(nba_queries, "_frames", lambda ds, seasons=2: nba_frames()),
                  mock.patch.object(nba_client, "current_season", lambda today=None: 2027),
                  mock.patch.object(NH, "_pos_table", lambda: TABLE),
                  mock.patch.object(NH, "_position", lambda player, position=None: "G")]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in reversed(self.p):
            p.stop()
        NH._memo.update(at=0.0, idx={})

    def test_games_newest_first_without_the_dnp(self):
        gs = NH.prop_games(NH._raw("Guard One"), "pts", 25.5)
        self.assertEqual([g["date"] for g in gs],
                         ["2026-11-02", "2026-10-31", "2026-10-27", "2026-04-10", "2026-04-08"])
        self.assertEqual([g["hit"] for g in gs], [True, False, True, True, False])
        self.assertEqual((gs[0]["opponent"], gs[0]["home"], gs[1]["opponent"], gs[1]["home"]),
                         ("MIA", True, "BOS", False))
        self.assertEqual((gs[0]["label"], gs[0]["season"]), ("11/2", "2026-27"))

    def test_combo_sums_like_the_grader(self):
        gs = NH.prop_games(NH._raw("guard one"), "pra", None)
        self.assertEqual(gs[0]["value"], 43.0)          # 30 + 5 + 8
        self.assertIsNone(gs[0]["hit"])

    def test_player_hitrate(self):
        r = NH.player_hitrate("Guard One", "pts", 25.5, 10, "MIA")
        self.assertTrue(r["ready"])
        self.assertEqual((r["hit"], r["n"], r["pct"]), (3, 5, 60))
        self.assertEqual(r["strip"], [1, 0, 1, 1, 0])
        self.assertEqual(r["season_avg"], 26.7)          # (30 + 22 + 28) / 3, the DNP left out
        self.assertEqual(r["graph_avg"], 25.8)
        self.assertEqual(r["season"], {"key": "2026-27", "label": "26/27", "n": 3})
        self.assertEqual(r["h2h"], {"opponent": "MIA", "n": 2})
        self.assertEqual(r["role"]["key"], "min")
        self.assertEqual(r["role"]["floor"], 28.0)      # 0.85 x median 34
        self.assertEqual(r["matchup"]["grade"], "A")
        self.assertEqual(r["matchup"]["label"], "matchup")
        self.assertEqual(len(r["games"]), 5)

    def test_unknown_player_and_prop(self):
        self.assertFalse(NH.player_hitrate("Nobody Here", "pts", 10.5)["ready"])
        self.assertEqual(NH.player_hitrate("Guard One", "steals", 1.5)["games"], [])

    def test_grade_ranks_position_defence(self):
        # MIA allows guards the most against expectation, DEN the least.
        g = NH.matchup_grade("Guard One", "pts", "MIA", raw=NH._raw("Guard One"), table=TABLE)
        self.assertEqual((g["rank"], g["of"], g["grade"], g["position"]), (3, 3, "A", "G"))
        self.assertIn("vs expectation to Gs", g["basis"])
        g = NH.matchup_grade("Guard One", "pts", "DEN", raw=NH._raw("Guard One"), table=TABLE)
        self.assertEqual((g["rank"], g["grade"]), (1, "F"))
        self.assertIsNone(NH.matchup_grade("Guard One", "pts", "", table=TABLE)["grade"])
        self.assertIsNone(NH.matchup_grade("Guard One", "pts", "MIA", table={})["grade"])

    def test_combo_weights_follow_his_output(self):
        w = NH.weights("pra", NH._raw("Guard One"))
        self.assertGreater(w["pts"], w["ast"])
        self.assertEqual(NH.weights("pts", []), {"pts": 1.0})
        self.assertEqual(NH.weights("steals", []), {})

    def test_context_chips(self):
        from nba import ratings
        with mock.patch.object(ratings, "defense_table", lambda *a, **k: DEF_TABLE):
            chips = NH.context("Guard One", "pts", "MIA", raw=NH._raw("Guard One"), table=TABLE)
        got = {c["key"]: c for c in chips}
        self.assertEqual(set(got), {"pos_def", "team_def", "pace", "p2", "fta"})
        self.assertEqual(got["pos_def"]["label"], "Def vs G · PTS")
        self.assertEqual((got["team_def"]["rank"], got["team_def"]["of"]), (3, 3))   # allows the most
        self.assertEqual((got["pace"]["rank"], got["pace"]["value"]), (3, "1st fastest"))
        self.assertEqual(got["fta"]["rank"], 1)
        self.assertEqual(got["fta"]["tone"], "tough")
        with mock.patch.object(ratings, "defense_table", lambda *a, **k: DEF_TABLE):
            threes = {c["key"] for c in NH.context("Guard One", "fg3m", "MIA", raw=[], table=TABLE)}
        self.assertIn("fg3a", threes)
        self.assertNotIn("fta", threes)

    def test_board_rows(self):
        rows = [{"player": "Guard One", "prop_type": "pts", "line": 25.5, "opponent": "MIA",
                 "team": "LAL", "tipoff": "2026-11-05T00:00Z", "slate_date": "2026-11-04",
                 "book": "prizepicks", "lean": "over", "model_projection": 27.1, "confidence": 61},
                {"player": "Nobody Here", "prop_type": "reb", "line": 4.5, "opponent": "BOS"},
                {"player": "Guard One", "prop_type": "steals", "line": 1.5}]
        out = NH.board_rows(rows, 10)
        self.assertEqual(len(out), 2)
        a, b = out
        self.assertEqual((a["hit"], a["n"], a["grade"], a["lean"], a["values"][:2]),
                         (3, 5, "A", "OVER", [30.0, 22.0]))
        self.assertEqual((b["n"], b["strip"], b["hit"]), (0, [], None))


TABLE = {"T": {"MIA": {"pts": 1.04, "reb": 1.0, "ast": 1.02, "fg3m": 1.0},
               "BOS": {"pts": 1.00, "reb": 1.0, "ast": 1.00, "fg3m": 1.0},
               "DEN": {"pts": 0.95, "reb": 1.0, "ast": 0.97, "fg3m": 1.0}},
         "D": {"MIA": {"G": {"pts": 1.02, "reb": 1.0, "ast": 1.0, "fg3m": 1.0}},
               "BOS": {"G": {"pts": 1.00, "reb": 1.0, "ast": 1.0, "fg3m": 1.0}},
               "DEN": {"G": {"pts": 0.99, "reb": 1.0, "ast": 1.0, "fg3m": 1.0}}},
         "n": {"MIA": 7, "BOS": 7, "DEN": 6}}

DEF_TABLE = {
    "MIA": {"pts_allowed_p100": 118.0, "reb_allowed_p100": 44.0, "ast_allowed_p100": 27.0,
            "fg3m_allowed_p100": 14.0, "pace_rank": 3, "pace": 104.0,
            "fg2pct_allowed": 0.56, "fg2pct_allowed_rank": 3,
            "fta_allowed_p100": 20.0, "fta_allowed_p100_rank": 1,
            "fg3a_allowed_p100": 40.0, "fg3a_allowed_p100_rank": 3},
    "BOS": {"pts_allowed_p100": 110.0, "reb_allowed_p100": 43.0, "ast_allowed_p100": 25.0,
            "fg3m_allowed_p100": 13.0, "pace_rank": 1, "pace": 97.0},
    "DEN": {"pts_allowed_p100": 112.0, "reb_allowed_p100": 45.0, "ast_allowed_p100": 26.0,
            "fg3m_allowed_p100": 12.0, "pace_rank": 2, "pace": 99.0},
    "_league": {}, "_season": 2027,
}


# ── NFL ──────────────────────────────────────────────────────────────────────
def nfl_week(season, rows):
    cols = ["player_display_name", "season", "week", "season_type", "team", "opponent_team",
            "game_id", "receptions", "receiving_yards", "rushing_yards", "passing_yards",
            "targets", "carries", "attempts"]
    return pd.DataFrame([(r[0], season, *r[1:]) for r in rows], columns=cols)


NFL_STATS = {
    2026: nfl_week(2026, [
        ("Wide Out", 8, "REG", "CIN", "PIT", "2026_08_CIN_PIT", 6, 88.0, 0.0, 0.0, 9, 0, 0),
        ("Wide Out", 7, "REG", "CIN", "MIA", "2026_07_MIA_CIN", 3, 41.0, 0.0, 0.0, 6, 0, 0),
        # Dressed, touched nothing, no snap: a VOID — never a red segment.
        ("Wide Out", 6, "REG", "CIN", "CLE", "2026_06_CIN_CLE", 0, 0.0, 0.0, 0.0, 0, 0, 0),
        # A defender of the same name on another club, on the field (snaps)
        # but never with the ball: not this player's game.
        ("Wide Out", 5, "REG", "NYJ", "NE", "2026_05_NYJ_NE", 0, 0.0, 0.0, 0.0, 0, 0, 0),
        ("Some Qb", 8, "REG", "BUF", "MIA", "2026_08_BUF_MIA", 0, 0.0, 12.0, 251.0, 0, 3, 34),
    ]),
    2025: nfl_week(2025, [
        ("Wide Out", 18, "REG", "CIN", "MIA", "2025_18_CIN_MIA", 7, 102.0, 0.0, 0.0, 10, 0, 0),
        ("Wide Out", 19, "POST", "CIN", "KC", "2025_19_CIN_KC", 9, 140.0, 0.0, 0.0, 12, 0, 0),
    ]),
    2024: nfl_week(2024, [
        ("Wide Out", 3, "REG", "CIN", "WAS", "2024_03_WAS_CIN", 5, 60.0, 0.0, 0.0, 8, 0, 0),
    ]),
}
_SNAP_COLS = ["game_id", "player", "game_type", "offense_pct", "offense_snaps", "defense_snaps",
              "st_snaps", "team", "opponent", "season", "week"]
NFL_SNAPS = {
    2026: pd.DataFrame([
        ("2026_08_CIN_PIT", "Wide Out", "REG", 0.92, 60, 0, 2, "CIN", "PIT", 2026, 8),
        ("2026_07_MIA_CIN", "Wide Out", "REG", 0.55, 33, 0, 1, "CIN", "MIA", 2026, 7),
        # Played 40 snaps and caught nothing — no stats row at all: a ZERO.
        ("2026_05_BAL_CIN", "Wide Out", "REG", 0.60, 40, 0, 0, "CIN", "BAL", 2026, 5),
        # A namesake on another club: never folded into this player.
        ("2026_05_NYJ_NE", "Wide Out", "REG", 0.0, 0, 30, 4, "NYJ", "NE", 2026, 5),
    ], columns=_SNAP_COLS),
    2025: pd.DataFrame([("2025_18_CIN_MIA", "Wide Out", "REG", 0.90, 58, 0, 0, "CIN", "MIA", 2025, 18)],
                       columns=_SNAP_COLS),
}


def nfl_load(dataset, season=None, ext="parquet"):
    if dataset == "stats_player_week":
        return NFL_STATS.get(season, pd.DataFrame())
    if dataset == "snap_counts":
        return NFL_SNAPS.get(season, pd.DataFrame())
    return pd.DataFrame()


NFL_DEF = {"PIT": {"rank": 4, "of": 32, "factor": 0.95, "raw": 6.12, "raw_label": "yds/att allowed"},
           "MIA": {"rank": 30, "of": 32, "factor": 1.08, "raw": 7.71, "raw_label": "yds/att allowed"}}


class Nfl(unittest.TestCase):

    def setUp(self):
        FH._memo.update(at=0.0, idx={})
        self.p = [mock.patch.object(nfl_client, "load", nfl_load),
                  mock.patch.object(nfl_client, "current_season", lambda today=None: 2026),
                  mock.patch.object(nfl_client, "current_week", lambda today=None: 9),
                  mock.patch.object(FH, "_defense", lambda prop: NFL_DEF)]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in reversed(self.p):
            p.stop()
        FH._memo.update(at=0.0, idx={})

    def test_games_follow_the_graders_rule(self):
        gs = FH.prop_games(FH._raw("Wide Out"), "receiving_yards", 60.5)
        # REG only (the playoff game is out), the no-snap zero row is a void,
        # the snap-only week 5 is a zero, the namesake is not folded in.
        self.assertEqual([(g["season"], g["week"]) for g in gs],
                         [(2026, 8), (2026, 7), (2026, 5), (2025, 18), (2024, 3)])
        self.assertEqual([g["value"] for g in gs], [88.0, 41.0, 0.0, 102.0, 60.0])
        self.assertEqual([g["hit"] for g in gs], [True, False, False, True, False])
        self.assertEqual([g["home"] for g in gs], [False, True, True, False, True])   # AWAY_HOME in the id
        self.assertEqual([g["snap_pct"] for g in gs], [92.0, 55.0, 60.0, 90.0, None])
        self.assertEqual(gs[0]["label"], "W8")

    def test_player_hitrate(self):
        r = FH.player_hitrate("Wide Out", "receiving_yards", 60.5, 10, "MIA")
        self.assertTrue(r["ready"])
        self.assertEqual((r["hit"], r["n"]), (2, 5))
        self.assertEqual(r["season_avg"], 43.0)          # (88 + 41 + 0) / 3
        self.assertEqual(r["h2h"], {"opponent": "MIA", "n": 2})
        self.assertIsNone(r["role"])                     # four snap rows, five needed
        self.assertEqual((r["matchup"]["grade"], r["matchup"]["rank"]), ("A", 30))
        self.assertIn("7.7 yds/att allowed", r["matchup"]["basis"])

    def test_board_rows_normalise_teams(self):
        rows = [{"player": "Wide Out", "prop_type": "receiving_yards", "line": 60.5, "team": "CIN",
                 "opponent": "PIT", "kickoff": "2026-11-06T01:15Z", "confidence": 0.64},
                {"player": "Some Qb", "prop_type": "pass_yards", "line": 230.5, "team": "BUF",
                 "opponent": "MIA"},
                {"player": "Wide Out", "prop_type": "fantasy", "line": 9.5}]
        out = FH.board_rows(rows, 10)
        self.assertEqual(len(out), 2)
        self.assertEqual((out[0]["grade"], out[0]["confidence"], out[0]["values"]),
                         ("F", 64.0, [88.0, 41.0, 0.0, 102.0, 60.0]))
        self.assertEqual((out[1]["hit"], out[1]["n"], out[1]["grade"]), (1, 1, "A"))

    def test_context(self):
        from nfl import ratings
        rt = {t: {"defense": {"success_rate": s, "explosive_rate": e, "sack_rate": k}}
              for t, s, e, k in (("MIA", 1.05, 1.10, 0.90), ("PIT", 0.95, 0.92, 1.12),
                                 ("BUF", 1.00, 1.00, 1.00))}
        with mock.patch.object(ratings, "team_ratings_blended", lambda **kw: rt):
            chips = FH.context("pass_yards", "MIA", table=NFL_DEF)
        got = {c["key"]: c for c in chips}
        self.assertEqual(set(got), {"family", "success", "explosive", "sacks"})
        self.assertEqual(got["family"]["value"], "7.7 yds/att allowed")
        self.assertEqual((got["success"]["rank"], got["success"]["of"]), (3, 3))
        self.assertEqual(got["sacks"]["rank"], 3)        # the lowest sack rate: the softest rush
        with mock.patch.object(ratings, "team_ratings_blended", lambda **kw: rt):
            self.assertNotIn("sacks", {c["key"] for c in FH.context("receptions", "MIA", table=NFL_DEF)})


# ── TENNIS AND THE DISPATCHER ────────────────────────────────────────────────
def tennis_stats():
    def m(date, opp, oid, surface, aces, tmg, df=2, early=False):
        return {"date": date, "opponent_name": opp, "opponent_id": oid, "surface": surface,
                "aces": aces, "total_match_games": tmg, "double_faults": df,
                "match_ended_early": early, "won": True, "tournament": "X"}
    return {"all_matches": [
        m("2026-11-01", "Rival One", 7, "Hard", 9, 22),
        m("2026-10-28", "Rival Two", 8, "Hard", 4, 19),
        m("2026-10-20", "Rival One", 7, "Clay", 2, 25),
        m("2026-10-15", "Rival Three", 9, "Hard", 1, 6, early=True),   # retired: not a miss
        m("2025-09-01", "Rival Four", 10, "Hard", 12, 30),
    ]}


class Tennis(unittest.TestCase):

    def setUp(self):
        SH._players.clear()
        SH._boards.clear()
        SH._ace_ranks.clear()

    def test_games_skip_retirements(self):
        gs = SH.tennis_games(tennis_stats(), "Aces", "ATP", 5.5)
        self.assertEqual([g["value"] for g in gs], [9.0, 4.0, 2.0, 12.0])
        self.assertEqual([g["hit"] for g in gs], [True, False, False, True])
        self.assertEqual(SH.tennis_games(tennis_stats(), "Break Points Won", "ATP"), [])

    def test_player_on_the_surface_cache_only(self):
        with mock.patch.object(SH, "_peek_stats", lambda pid: tennis_stats()), \
                mock.patch.object(SH, "_fetch_stats", side_effect=AssertionError("fetched")), \
                mock.patch.object(SH, "_ace_returners", lambda surface: {"7": 1.2, "8": 0.8, "9": 1.0}):
            r = SH.tennis_player("Server", "Aces", 5.5, 10, opponent="Rival One", player_id="1",
                                 opponent_id="7", tour="ATP", surface="hard", cached_only=True)
        self.assertEqual((r["hit"], r["n"]), (2, 3))     # the three hard-court matches
        self.assertEqual(r["role"]["key"], "surface")
        self.assertTrue(r["role"]["default"])
        self.assertEqual(r["h2h"]["n"], 2)                 # both meetings, any surface
        self.assertEqual(len(r["games"]), 4)               # every surface, for the toggle
        self.assertEqual((r["matchup"]["rank"], r["matchup"]["of"], r["matchup"]["grade"]), (3, 3, "A"))
        self.assertEqual(r["context"][0]["key"], "returner")

    def test_no_grade_beyond_aces(self):
        self.assertIsNone(SH.tennis_grade("Total Games", "7", "Hard")["grade"])

    def test_board_dispatch_cached_and_filtered(self):
        calls = []

        def source(sport, book):
            calls.append((sport, book))
            return ([{"player": "Guard One", "prop_type": "pts", "line": 25.5, "opponent": "MIA"},
                     {"player": "Guard One", "prop_type": "reb", "line": 4.5, "opponent": "MIA"}],
                    ["2026-11-04"])

        fake = [{"prop": "pts", "player": "Guard One"}, {"prop": "reb", "player": "Guard One"}]
        with mock.patch.object(SH, "_board_source", source), \
                mock.patch.object(NH, "board_rows", lambda rows, n=10: list(fake)):
            a = SH.board("nba", "prizepicks")
            b = SH.board("NBA", "PrizePicks", prop="reb")
        self.assertEqual(calls, [("nba", "prizepicks")])   # the second read is the cached one
        self.assertTrue(a["ready"])
        self.assertEqual([p["key"] for p in a["props"]], ["pts", "reb"])
        self.assertEqual([r["prop"] for r in b["rows"]], ["reb"])

    def test_board_never_raises(self):
        with mock.patch.object(SH, "_board_source", side_effect=RuntimeError("db down")):
            out = SH.board("nfl", "underdog")
        self.assertEqual((out["ready"], out["rows"], out["reason"]), (False, [], "unavailable"))
        self.assertFalse(SH.board("mlb", "prizepicks")["ready"])
        self.assertFalse(SH.player("nba", "", "pts")["ready"])


# ── the routes ───────────────────────────────────────────────────────────────
class Routes(unittest.TestCase):

    def test_registered_and_member_gated(self):
        import logging
        import warnings
        root = logging.getLogger()
        handlers, level = list(root.handlers), root.level
        logging.disable(logging.INFO)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                import main  # noqa: E402
        finally:
            logging.disable(logging.NOTSET)
            root.handlers[:] = handlers
            root.setLevel(level)
        have = {(m, r.path) for r in main.app.routes for m in (getattr(r, "methods", None) or ())}
        self.assertIn(("GET", "/api/hitrate"), have)
        self.assertIn(("GET", "/api/hitrate/board"), have)
        from src import gate
        self.assertEqual(gate.classify("GET", "/api/hitrate"), "premium")
        self.assertEqual(gate.classify("GET", "/api/hitrate/board"), "premium")


# ── the embed builder ────────────────────────────────────────────────────────
def board_payload():
    def row(player, hit, n, strip, line=6.5, grade="B", prop="ast"):
        return {"player": player, "team": "MIN", "opponent": "HOU", "prop": prop,
                "prop_label": "Assists", "line": line, "strip": strip, "hit": hit, "n": n,
                "pct": round(100 * hit / n) if n else None, "avg": 7.2, "season_avg": 6.9,
                "grade": grade}
    return {"sport": "nba", "n": 10, "props": [{"key": "ast", "label": "Assists", "count": 4}],
            "rows": [row("Seven Of Ten", 7, 10, [1, 1, 0, 1, 1, 1, 0, 1, 0, 1]),
                     row("Nine Of Ten", 9, 10, [1] * 8 + [0, 1]),
                     row("Too Few", 3, 3, [1, 1, 1]),
                     row("No Line", 5, 10, [1] * 5 + [0] * 5, line=None),
                     row("Pushes", 6, 10, [None, 1, 1, 0, 1, 1, 0, 1, 1, 0], grade=None)]}


class Embed(unittest.TestCase):

    def test_strip_reads_oldest_to_newest(self):
        self.assertEqual(EMB.strip({"strip": [1, 0, None]}), "⬜🟥🟩")

    def test_ranked_best_first_with_enough_games(self):
        names = [r["player"] for r in EMB.rank_rows(board_payload()["rows"])]
        self.assertEqual(names, ["Nine Of Ten", "Seven Of Ten", "Pushes"])

    def test_payload_shape_spacing_and_limits(self):
        when = dt.date(2026, 11, 4)
        ps = EMB.embed_payloads(board_payload(), when)
        self.assertEqual(len(ps), 1)
        p = ps[0]
        self.assertEqual(p["title"], "🔥 Hit Rates · 🏀 NBA Assists · 11/4")
        self.assertIn("A reading, not a pick", p["description"])
        self.assertEqual(p["color"], EMB.COLOR_HITRATES)
        f = p["fields"][0]
        self.assertEqual(f["name"], "Nine Of Ten · MIN vs HOU")
        self.assertTrue(f["value"].startswith("🟩🟥" + "🟩" * 8 + "  **9/10** · 6.5 Ast"))
        self.assertIn("Matchup 🟢 **B**", f["value"])
        self.assertTrue(f["value"].endswith("\n" + EMB.ZWS))
        self.assertFalse(f["inline"])
        self.assertNotIn("Matchup", p["fields"][2]["value"])       # no grade, no matchup line
        big = dict(board_payload(), rows=[dict(board_payload()["rows"][1], player=f"P{i}" * 60)
                                          for i in range(40)])
        q = EMB.embed_payloads(big, when, top=40)[0]
        self.assertLessEqual(len(q["fields"]), EMB.MAX_FIELDS)
        self.assertLessEqual(EMB._size(q), EMB.MAX_TOTAL)
        self.assertTrue(all(len(x["name"]) <= EMB.MAX_NAME for x in q["fields"]))

    def test_nothing_qualifies(self):
        self.assertEqual(EMB.embed_payloads({"sport": "nfl", "rows": []}), [])
        self.assertEqual(EMB.embed_payloads(None), [])


if __name__ == "__main__":
    unittest.main()
