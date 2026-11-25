"""CS2 esports data layer (docs/revamp/PLAN.md track B, FREEZE_LOG 104) — SHADOW.

Pins:
  * the bo3.gg parsers on saved, trimmed real payloads (tests/fixtures/esports):
    a match, a match detail (maps with scorelines and winning team ids), one
    map's ten player rows with the bo3 player and team embedded, a roster;
    and the guard that treats bo3's silently-ignored filters as "no match";
  * the store against in-memory SQLite: one match written, re-written without
    duplicates (idempotent merge), team-perspective map reads, the shadow log
    unique on (slate, book, player, market, line, version) and its grading;
  * the stats math: per-round rates, n-maps shrinkage, form, vs-team, map
    pool / veto tendency / likely maps, the opponent factor's direction and
    clamp, the role proxy (AWP marked TODO), maps-1-2 hit rates;
  * the model: scorelines sum to one, the MR12 race inverts, more rounds
    mean more kills, a stronger opponent means fewer, probabilities sum to
    one with pushes kept apart, headshots thin the kills;
  * the name join: exact, leetspeak, slug suffixes, ambiguity resolved by
    team or left unpriced, combos never joined; lazy adapters that fail
    cost only their own book.

    cd backend && py -3 -m unittest tests.test_esports_cs2 -v

No network and no Postgres.
"""
import json
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from esports.cs2 import client, lines, model, stats, store  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "esports")


def fx(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as fh:
        return json.load(fh)


def detail_and_stats():
    det = client.parse_match_detail(fx("bo3_match_detail.json"))
    rows = [client.parse_player_stat(r) for r in fx("bo3_players_stats.json")]
    return det, {rows[0]["game_id"]: rows}


# ── synthetic per-map rows for the stats and model tests ────────────────────
def prow(pid, game, match, number, mp, kills, rounds=22, won=1, hs=None, fk=2, fd=2, ast=4,
         team=1, opp=2, date="2026-11-10T12:00:00Z", kast=0.7):
    return {"player_id": pid, "game_id": game, "match_id": match, "number": number, "map": mp,
            "kills": kills, "rounds": rounds, "won": won, "headshots": hs if hs is not None else kills // 2,
            "first_kills": fk, "first_deaths": fd, "assists": ast, "team_id": team, "opponent_id": opp,
            "date": date, "kast": kast}


# ═════════════════════════════════════════════════════════════════════════════
class ClientParsers(unittest.TestCase):
    def test_map_key(self):
        self.assertEqual(client.map_key("de_dust2"), "dust2")
        self.assertEqual(client.map_key("Mirage"), "mirage")
        self.assertEqual(client.map_key(None), "")

    def test_query_string_keeps_brackets(self):
        qs = client._qs({"filter[matches.tier][in]": ["s", "a"], "page[limit]": 50,
                         "filter[matches.start_date][gt]": "2026-11-21T00:00:00Z", "skip": None})
        self.assertIn("filter[matches.tier][in]=s,a", qs)
        self.assertIn("page[limit]=50", qs)
        self.assertIn("filter[matches.start_date][gt]=2026-11-21T00:00:00Z", qs)
        self.assertNotIn("skip", qs)

    def test_parse_match(self):
        m = client.parse_match(fx("bo3_matches_finished.json")["results"][0])
        self.assertEqual((m["id"], m["tier"], m["bo_type"], m["team1_id"], m["team2_id"]), (133492, "a", 5, 36, 776))
        self.assertEqual(m["winner_team_id"], 776)
        self.assertEqual(m["status"], "finished")

    def test_parse_match_detail_maps_on_team_sides(self):
        det = client.parse_match_detail(fx("bo3_match_detail.json"))
        self.assertEqual(det["match"]["tournament"], "Stake Ranked Episode 6")
        self.assertEqual({t["id"]: t["rank"] for t in det["teams"]}, {36: 44, 776: 40})
        self.assertEqual([g["number"] for g in det["maps"]], [1, 2, 3, 4])
        m1 = det["maps"][0]
        self.assertEqual((m1["map"], m1["winner_team_id"], m1["rounds"]), ("nuke", 776, 22))
        # Luminosity (776) is team2 and won map 1 13-9
        self.assertEqual((m1["team1_rounds"], m1["team2_rounds"]), (9, 13))
        m3 = det["maps"][2]                       # cache: Sangal (team1) won 13-11
        self.assertEqual((m3["map"], m3["team1_rounds"], m3["team2_rounds"]), ("cache", 13, 11))

    def test_parse_player_stat_embeds_player_and_team(self):
        rows = [client.parse_player_stat(r) for r in fx("bo3_players_stats.json")]
        self.assertEqual(len(rows), 10)
        afro = next(r for r in rows if r["nickname"] == "afro")
        self.assertEqual((afro["player_id"], afro["slug"], afro["team_id"], afro["team_rank"]), (26097, "afro", 776, 40))
        self.assertEqual((afro["kills"], afro["headshots"], afro["first_kills"]), (22, 7, 4))
        self.assertTrue(afro["won"])
        self.assertEqual({r["team_id"] for r in rows}, {36, 776})
        self.assertEqual(sum(1 for r in rows if r["won"]), 5)

    def test_parse_team_flags_coach(self):
        t = client.parse_team(fx("bo3_team.json"))
        self.assertEqual((t["name"], t["rank"]), ("Vitality", 2))
        self.assertEqual(sum(1 for p in t["players"] if p["is_coach"]), 1)
        self.assertEqual(len([p for p in t["players"] if not p["is_coach"]]), 5)

    def test_matches_page_parses_and_counts(self):
        with mock.patch.object(client, "_get", return_value=fx("bo3_matches_upcoming.json")) as g:
            rows, total = client.matches_page("upcoming", ("s", "a"), after="2026-11-20T00:00:00Z")
        self.assertEqual(total, 319)
        self.assertEqual(len(rows), 3)
        params = g.call_args[0][1]
        self.assertEqual(params["filter[matches.status][in]"], "upcoming")
        self.assertEqual(params["filter[matches.start_date][gt]"], "2026-11-20T00:00:00Z")

    def test_find_player_rejects_an_ignored_filter(self):
        corpus = {"total": {"count": 20775}, "results": [{"id": 3, "nickname": "flamie"}]}
        with mock.patch.object(client, "_get", return_value=corpus):
            self.assertIsNone(client.find_player("nobody"))
        one = {"total": {"count": 1}, "results": [{"id": 18452, "slug": "zywoo", "nickname": "ZywOo", "team_id": 667}]}
        with mock.patch.object(client, "_get", return_value=one):
            self.assertEqual(client.find_player("ZywOo")["id"], 18452)

    def test_get_never_raises(self):
        from src.books import http
        with mock.patch.object(http, "get_json", side_effect=http.Blocked("challenge")):
            self.assertIsNone(client._get("/matches"))
        with mock.patch.object(http, "get_json", side_effect=RuntimeError("boom")):
            self.assertIsNone(client._get("/matches"))


# ═════════════════════════════════════════════════════════════════════════════
class Store(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(store.init("sqlite://"))

    def test_save_match_counts_and_idempotent(self):
        det, st = detail_and_stats()
        w = store.save_match(det, st)
        self.assertEqual(w["player_maps"], 10)
        c = store.counts()
        self.assertEqual((c["matches"], c["maps"], c["player_maps"], c["players"], c["teams"]), (1, 4, 10, 10, 2))
        ms = store.match_state(133492)
        self.assertEqual((ms["maps_total"], ms["maps_loaded"], ms["done"], ms["attempts"]), (4, 1, 0, 1))
        store.save_match(det, st)                  # the same match again
        c2 = store.counts()
        self.assertEqual(c, c2)
        self.assertEqual(store.match_state(133492)["attempts"], 2)

    def test_player_rows_carry_opponent_and_rounds(self):
        det, st = detail_and_stats()
        store.save_match(det, st)
        afro = store.player_maps(player_id=26097)
        self.assertEqual(len(afro), 1)
        r = afro[0]
        self.assertEqual((r["map"], r["number"], r["team_id"], r["opponent_id"]), ("nuke", 1, 776, 36))
        self.assertEqual((r["team_rounds"], r["opp_rounds"], r["rounds"], r["won"]), (13, 9, 22, 1))

    def test_upsert_updates_in_place(self):
        store.upsert("teams", [{"id": 776, "name": "Luminosity", "rank": 40}])
        store.upsert("teams", [{"id": 776, "name": "Luminosity", "rank": 33}])
        t = store.teams()
        self.assertEqual(len(t), 1)
        self.assertEqual(t[776]["rank"], 33)

    def test_team_maps_from_the_teams_side(self):
        det, st = detail_and_stats()
        store.save_match(det, st)
        lum = {g["map"]: g for g in store.team_maps(776)}
        self.assertEqual(set(lum), {"nuke", "mirage", "cache", "dust2"})
        self.assertTrue(lum["nuke"]["won"])
        self.assertFalse(lum["cache"]["won"])
        self.assertEqual((lum["cache"]["team_rounds"], lum["cache"]["opp_rounds"]), (11, 13))

    def test_shadow_log_unique_and_graded(self):
        row = {"slate_date": "2026-11-24", "book": "prizepicks", "player": "afro", "player_key": "afro",
               "market": "kills_m12", "line": 32.5, "mean": 34.1, "p_over": 0.56, "p_under": 0.44,
               "p_push": 0.0, "lean": "OVER", "model_version": model.MODEL_VERSION, "inputs": {"a": 1}}
        self.assertEqual(store.log_shadow([row]), 1)
        self.assertEqual(store.log_shadow([row]), 0)          # first price of the day stands
        rows = store.shadow_rows("2026-11-24")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["sport"], "cs2")
        self.assertEqual(rows[0]["result"], "PENDING")
        self.assertTrue(store.grade_shadow(rows[0]["id"], 35))
        self.assertEqual(store.shadow_rows("2026-11-24")[0]["result"], "W")
        self.assertTrue(store.grade_shadow(rows[0]["id"], 30))
        self.assertEqual(store.shadow_rows("2026-11-24")[0]["result"], "L")

    def test_no_engine_degrades(self):
        with mock.patch.object(store, "_Session", None):
            self.assertEqual(store.upsert("teams", [{"id": 1}]), 0)
            self.assertEqual(store.player_maps(1), [])
            self.assertEqual(store.log_shadow([{"x": 1}]), 0)


# ═════════════════════════════════════════════════════════════════════════════
class Stats(unittest.TestCase):
    def setUp(self):
        self.rows = [
            prow(1, 10, 100, 1, "mirage", 20, 20, date="2026-11-01T00:00:00Z"),
            prow(1, 11, 100, 2, "nuke", 10, 25, won=0, date="2026-11-01T01:00:00Z"),
            prow(1, 12, 101, 1, "mirage", 18, 20, date="2026-11-05T00:00:00Z", opp=3),
            prow(1, 13, 101, 2, "mirage", 22, 24, date="2026-11-05T01:00:00Z", opp=3),
        ]

    def test_kpr_and_hs(self):
        self.assertAlmostEqual(stats.kpr(self.rows), 70 / 89)
        self.assertAlmostEqual(stats.hs_pct([prow(1, 1, 1, 1, "m", 20, hs=12)]), 0.6)
        self.assertIsNone(stats.kpr([]))

    def test_shrink(self):
        self.assertAlmostEqual(stats.shrink(1.0, 6, 0.5, k=6), 0.75)
        self.assertEqual(stats.shrink(None, 3, 0.5), 0.5)

    def test_kpr_by_map_shrinks_toward_overall(self):
        by = stats.kpr_by_map(self.rows)
        overall = stats.kpr(self.rows)
        raw = by["nuke"]["kpr_raw"]
        self.assertAlmostEqual(raw, 10 / 25)
        self.assertTrue(raw < by["nuke"]["kpr"] < overall)
        self.assertEqual(by["mirage"]["n"], 3)

    def test_form_and_vs_team(self):
        f = stats.recent_form(self.rows, n=2)
        self.assertEqual(f["n"], 2)
        self.assertAlmostEqual(f["kpr"], 40 / 44)
        v = stats.vs_team(self.rows, 3)
        self.assertEqual((v["maps"], v["kills_per_map"]), (2, 20.0))

    def test_rank_strength_and_opponent_factor(self):
        self.assertAlmostEqual(stats.p_map_win(10, 10), 0.5)
        self.assertGreater(stats.p_map_win(2, 40), 0.8)
        self.assertLess(stats.p_map_win(40, 2), 0.2)
        self.assertLess(stats.opponent_factor(5, 30), 1.0)
        self.assertGreater(stats.opponent_factor(90, 30), 1.0)
        self.assertEqual(stats.opponent_factor(1, 10000), stats.OPP_CLAMP[0])
        self.assertAlmostEqual(stats.opponent_factor(None, None), 1.0)   # both default rank

    def test_hits_maps_1_2(self):
        vals = stats.match_values(self.rows, "kills_m12")
        self.assertEqual([v["value"] for v in vals], [40, 30])           # newest first
        h = stats.hits(self.rows, "kills_m12", 30)
        self.assertEqual((h["n"], h["over"], h["push"], h["under"]), (2, 1, 1, 0))
        self.assertEqual(h["rate"], 1.0)
        h1 = stats.hits(self.rows, "kills_m1", 19.5)
        self.assertEqual((h1["n"], h1["over"]), (2, 0 + (1 if 20 > 19.5 else 0)))
        h2h = stats.hits(self.rows, "kills_m12", 35.5, opponent_id=3)
        self.assertEqual((h2h["n"], h2h["over"]), (1, 1))
        # a match missing map 2 is left out of maps 1-2
        lone = [prow(1, 20, 200, 1, "mirage", 25)]
        self.assertEqual(stats.hits(lone, "kills_m12", 10)["n"], 0)
        self.assertEqual(set(stats.hit_windows(self.rows, "kills_m12", 30, opponent_id=3)), {"L5", "L10", "L20", "ALL", "H2H"})

    def test_pool_veto_likely(self):
        maps_rows = [{"map": m} for m in ["mirage"] * 5 + ["nuke"] * 3 + ["dust2"] * 2]
        pool = stats.active_pool(maps_rows)
        self.assertEqual(pool, ["mirage", "nuke", "dust2"])
        team = [{"map": "mirage", "won": True}, {"map": "mirage", "won": False}, {"map": "nuke", "won": True}]
        tp = stats.team_map_pool(team, pool)
        self.assertEqual(tp["maps"]["mirage"]["played"], 2)
        self.assertEqual(tp["never_played"], ["dust2"])
        vt = stats.veto_tendency(tp, pool)
        self.assertGreater(vt["mirage"], 1.0)
        self.assertEqual(vt["dust2"], 0.0)
        lm = stats.likely_maps(tp, tp, pool)
        self.assertAlmostEqual(sum(lm.values()), 1.0)
        self.assertEqual(next(iter(lm)), "mirage")

    def test_role_proxy(self):
        allr = []
        for g in range(6):
            allr.append(prow(1, g, g, 1, "mirage", 20, fk=6, fd=3, team=1))          # the entry
            for p in (2, 3, 4, 5):
                allr.append(prow(p, g, g, 1, "mirage", 15, fk=1, fd=2, team=1))
        totals = stats.team_game_totals(allr)
        lg = stats.league_refs(allr)
        entry = stats.role_proxy([r for r in allr if r["player_id"] == 1], totals, lg)
        self.assertAlmostEqual(entry["fk_share"], 0.6)
        self.assertEqual(entry["label"], "entry")
        self.assertIsNone(entry["awp"])
        self.assertIn("TODO", entry["awp_note"])

    def test_league_refs_split_by_result(self):
        allr = [prow(p, g, g, 1, "mirage", 18 if w else 12, 22, won=w)
                for g in range(10) for p, w in ((1, 1), (2, 0), (3, 1), (4, 0), (5, 1), (6, 0))]
        lg = stats.league_refs(allr)
        self.assertGreater(lg["win_ratio"], 1.0)
        self.assertLess(lg["loss_ratio"], 1.0)
        self.assertAlmostEqual(lg["rounds_per_map"], 22.0)


# ═════════════════════════════════════════════════════════════════════════════
class Model(unittest.TestCase):
    REFS = {"kpr": 0.67, "win_ratio": 1.09, "loss_ratio": 0.91, "hs_pct": 0.5, "dispersion": 1.4}

    def profile(self, kpr=0.75):
        return {"maps": 30, "kpr": kpr, "kpr_raw": kpr, "kpr_by_map": {}, "hs_pct": 0.45,
                "form": {"n": 10, "kpr": kpr}, "role": {"label": "rifler"}, "ref_rank": 30, "win_share": 0.5}

    def test_scorelines_sum_to_one(self):
        for q in (0.3, 0.5, 0.62, 0.8):
            self.assertAlmostEqual(sum(p for _, _, p in model.map_scorelines(q)), 1.0, places=9)
        self.assertAlmostEqual(model.p_map_from_q(0.5), 0.5, places=9)
        self.assertGreater(model.p_map_from_q(0.55), 0.6)

    def test_q_inverts_the_race(self):
        for p in (0.3, 0.5, 0.75, 0.9):
            self.assertAlmostEqual(model.p_map_from_q(model.q_for_pmap(p)), p, places=4)

    def test_more_rounds_more_kills(self):
        even = model.map_scorelines(0.5)
        lop = model.map_scorelines(0.7)
        self.assertGreater(model.expected_rounds(even), model.expected_rounds(lop))
        m_even = sum(k * p for k, p in enumerate(model.kills_pmf_map(0.7, 0.7, even, 1.3)))
        m_lop = sum(k * p for k, p in enumerate(model.kills_pmf_map(0.7, 0.7, lop, 1.3)))
        self.assertGreater(m_even, m_lop)

    def test_stronger_opponent_fewer_kills(self):
        prof = self.profile()
        strong = model.project(prof, "kills_m12", 30.5, team_rank=30, opp_rank=3, refs=self.REFS)
        weak = model.project(prof, "kills_m12", 30.5, team_rank=30, opp_rank=90, refs=self.REFS)
        self.assertLess(strong["mean"], weak["mean"])
        self.assertLess(strong["p_over"], weak["p_over"])

    def test_probabilities_and_pushes(self):
        prof = self.profile()
        p = model.project(prof, "kills_m12", 33.0, team_rank=20, opp_rank=20, refs=self.REFS)
        self.assertAlmostEqual(p["p_over"] + p["p_under"] + p["p_push"], 1.0, places=3)
        self.assertGreater(p["p_push"], 0.0)                  # whole line can push
        half = model.project(prof, "kills_m12", 33.5, team_rank=20, opp_rank=20, refs=self.REFS)
        self.assertEqual(half["p_push"], 0.0)
        self.assertIn(p["lean"], ("OVER", "UNDER"))

    def test_m12_twice_m1_and_headshots_thin(self):
        prof = self.profile()
        m1 = model.project(prof, "kills_m1", 15.5, team_rank=20, opp_rank=20, refs=self.REFS)
        m12 = model.project(prof, "kills_m12", 30.5, team_rank=20, opp_rank=20, refs=self.REFS)
        self.assertAlmostEqual(m12["mean"], 2 * m1["mean"], delta=0.05)
        hs = model.project(prof, "hs_m12", 14.5, team_rank=20, opp_rank=20, refs=self.REFS)
        self.assertAlmostEqual(hs["mean"], m12["mean"] * prof["hs_pct"], delta=0.1)

    def test_unknown_market(self):
        with self.assertRaises(ValueError):
            model.project(self.profile(), "assists_m12", 5.5, team_rank=1, opp_rank=2, refs=self.REFS)

    def test_shadow_row_and_log(self):
        store.init("sqlite://")
        prof = self.profile()
        p = model.project(prof, "kills_m12", 30.5, team_rank=20, opp_rank=25, refs=self.REFS)
        off = {"book": "underdog", "player": "ZywOo", "team": "Vitality", "opponent": "MOUZ",
               "start": "2026-11-24T18:00:00Z", "market": "kills_m12", "line": 30.5}
        row = model.shadow_row(off, p, {"id": 18452})
        self.assertEqual((row["slate_date"], row["player_key"], row["player_id"]), ("2026-11-24", "zywoo", 18452))
        self.assertEqual(model.log_shadow([row]), 1)
        self.assertEqual(store.shadow_rows()[0]["sport"], "cs2")


class ModelV1(unittest.TestCase):
    """FREEZE_LOG 108: the vectorised pmfs, the fair line, Elo strength and
    the calibrated confidence."""
    REFS = Model.REFS

    def test_nb_matrix_is_core_odds(self):
        from core.odds import nb_pmf
        for mu, d in ((12.3, 1.35), (0.0, 1.4), (5.0, 1.0), (31.7, 2.1)):
            row = model._nb_matrix([mu], d, 60)[0]
            for k in (0, 1, 5, 12, 30, 60):
                self.assertAlmostEqual(row[k], nb_pmf(k, mu, d), places=12)

    def test_thin_and_convolve_keep_mass_and_mean(self):
        pmf = model._nb_pmf_vec(14.0, 1.3, 70)
        th = model.thin(pmf, 0.45)
        self.assertAlmostEqual(sum(th), sum(pmf), places=9)
        self.assertAlmostEqual(sum(k * p for k, p in enumerate(th)), 0.45 * sum(k * p for k, p in enumerate(pmf)),
                               places=6)
        two = model.convolve(pmf, pmf)
        self.assertAlmostEqual(sum(k * p for k, p in enumerate(two)), 2 * sum(k * p for k, p in enumerate(pmf)),
                               places=6)

    def test_lean_always_agrees_with_the_fair_line(self):
        # operator 2026-10-12: a projection above the line with an UNDER beside it is a bug
        prof = Model().profile()
        for mk, lines in (("kills_m1", (10.5, 13, 14.5, 15, 16.5, 20.5)), ("hs_m12", (10, 12.5, 14, 15.5))):
            for ln in lines:
                p = model.project(prof, mk, ln, refs=self.REFS, p_map=0.55, opp_factor=1.0, calib={})
                self.assertEqual(p["lean"] == "OVER", p["projection"] > ln or
                                 (p["projection"] == ln and p["p_over_settled"] >= 0.5), (mk, ln, p["projection"]))
                self.assertEqual(p["lean"] == "OVER", p["p_over_settled"] >= 0.5, (mk, ln))
                self.assertAlmostEqual(p["edge"], round(p["projection"] - ln, 2), places=2)

    def test_elo_book(self):
        maps = [{"begin_at": "2026-11-01T10:00:00Z", "team1_id": 1, "team2_id": 2, "winner_team_id": 1},
                {"begin_at": "2026-11-01T11:00:00Z", "team1_id": 1, "team2_id": 2, "winner_team_id": 1},
                {"begin_at": "2026-11-02T10:00:00Z", "team1_id": 3, "team2_id": 2, "winner_team_id": 2}]
        elo = stats.EloBook().feed(maps)
        self.assertEqual(elo.at(1, "2026-11-01T09:00:00Z"), stats.ELO_BASE)       # before its first map
        self.assertGreater(elo.at(1, "2026-11-01T10:30:00Z"), stats.ELO_BASE)      # after map 1 only
        self.assertLess(elo.at(1, "2026-11-01T10:30:00Z"), elo.at(1))              # map 2 not yet counted
        self.assertLess(elo.at(2, "2026-11-01T23:00:00Z"), stats.ELO_BASE)
        self.assertAlmostEqual(stats.p_map_elo(1600, 1400), 1 / (1 + 10 ** (-0.5)), places=9)
        self.assertAlmostEqual(stats.p_map_elo(1500, 1500), 0.5)
        self.assertLess(stats.opponent_factor_elo(1700, 1500), 1.0)
        self.assertGreaterEqual(stats.opponent_factor_elo(2400, 1500), stats.OPP_CLAMP[0])

    def test_strength_overrides_move_the_number(self):
        prof = Model().profile()
        fav = model.project(prof, "kills_m1", 15.5, refs=self.REFS, p_map=0.8, opp_factor=1.1, calib={})
        dog = model.project(prof, "kills_m1", 15.5, refs=self.REFS, p_map=0.2, opp_factor=0.9, calib={})
        self.assertGreater(fav["mean"], dog["mean"])

    def test_calibration(self):
        self.assertAlmostEqual(model.calibrated(0.62, None), 0.62)
        cal = {"a": 0.0, "b": 0.75}
        self.assertLess(model.calibrated(0.70, cal), 0.70)                       # shrinks an overconfident model
        self.assertGreater(model.calibrated(0.70, cal), model.calibrated(0.60, cal))
        p = model.project(Model().profile(), "kills_m1", 15.5, refs=self.REFS, p_map=0.5, opp_factor=1.0)
        self.assertEqual(p["confidence"], int(round(100 * model.calibrated(p["p_lean"], model.CALIB["kills_m1"]))))

    def test_backtest_half_and_calibration_fit(self):
        from esports.cs2 import backtest
        self.assertEqual((backtest.half(14.2), backtest.half(14.9), backtest.half(0.3)), (14.5, 14.5, 0.5))
        # an overconfident model: it says p, the lean hits 0.5 + (p − 0.5) / 2
        rows = []
        for j in range(8):
            p = 0.52 + 0.04 * j
            hits = round(1000 * (0.5 + (p - 0.5) / 2))
            rows += [{"p_lean": p, "lean": "OVER", "line": 10.5, "actual": 11 if i < hits else 10}
                     for i in range(1000)]
        cal = backtest.fit_calibration(rows)
        self.assertTrue(0.35 < cal["b"] < 0.65, cal)                  # ~0.5: halve the logit
        self.assertLess(abs(cal["a"]), 0.05)


class Service(unittest.TestCase):
    """The shared interface over the store (esports/cs2/service.py)."""

    def setUp(self):
        from esports.cs2 import service
        self.service = service
        store.init("sqlite://")
        rows, maps = [], []
        t = 0
        for mid in range(1, 15):                          # 14 matches of afro (team 776) vs 36
            for num in (1, 2):
                gid = mid * 10 + num
                won = (mid + num) % 3 != 0
                d = f"2026-11-{1 + mid:02d}T{10 + num:02d}:00:00Z"
                maps.append({"id": gid, "match_id": mid, "number": num, "map": "mirage" if num == 1 else "nuke",
                             "begin_at": d, "team1_id": 776, "team2_id": 36,
                             "winner_team_id": 776 if won else 36, "loser_team_id": 36 if won else 776})
                rows.append({"game_id": gid, "player_id": 26097, "match_id": mid, "number": num,
                             "map": "mirage" if num == 1 else "nuke", "date": d, "nickname": "afro",
                             "team_id": 776, "opponent_id": 36, "won": 1 if won else 0, "rounds": 22,
                             "kills": 14 + (t % 7), "headshots": 6 + (t % 4), "first_kills": 2, "first_deaths": 2,
                             "assists": 3, "deaths": 14})
                t += 1
        store.upsert("maps", maps)
        store.upsert("player_maps", rows)
        store.upsert("players", [{"id": 26097, "nickname": "afro", "slug": "afro", "team_id": 776}])
        store.upsert("teams", [{"id": 776, "name": "Luminosity", "rank": 40}, {"id": 36, "name": "MIBR", "rank": 30}])
        service._ctx.update(at=0.0, data=None)
        self.addCleanup(lambda: service._ctx.update(at=0.0, data=None))

    def test_project_interface(self):
        with mock.patch.object(self.service, "SINCE_DAYS", 10000):
            p = self.service.project("afro", "kills_m1", 16.5, opponent="MIBR")
            self.assertEqual((p["player"], p["player_id"], p["market"], p["line"]), ("afro", 26097, "kills_m1", 16.5))
            for k in ("projection", "projection_mean", "p_over", "lean", "confidence", "edge", "drivers", "games"):
                self.assertIn(k, p)
            self.assertEqual(p["lean"] == "OVER", p["projection"] > 16.5)
            self.assertEqual(len(p["games"]), 14)
            self.assertEqual(self.service.project("nobody", "kills_m1", 16.5), {})
            self.assertEqual(self.service.project("afro", "assists_m12", 5.5), {})
            board = self.service.price_board([{"player": "afro", "player_key": "afro", "market": "kills_m1",
                                               "line": 16.5, "opponent": "MIBR"}])
            self.assertEqual(set(board), {("afro", "kills_m1")})
            self.assertEqual(self.service.search("afr")[0]["name"], "afro")
            self.assertEqual(len(self.service.player_log("afro")), 14)

    def test_v2_is_live_and_v1_selectable(self):
        # FREEZE_LOG 117 (operator 11/24): "cs2 should be on the best performing version"
        with mock.patch.object(self.service, "SINCE_DAYS", 10000):
            self.assertEqual(self.service.STRUCTURE, "v2")
            self.assertEqual(self.service.MODEL_VERSION, model.V2_MODEL_VERSION)
            self.assertTrue(hasattr(self.service, "display_drivers"))          # v2's labelled list is live
            v1 = self.service.project("afro", "kills_m1", 16.5, opponent="MIBR", structure="v1")
            self.assertEqual(v1["model_version"], model.V1_MODEL_VERSION)
            self.assertIn("win_ratio", v1["drivers"])
            v2 = self.service.project("afro", "kills_m1", 16.5, opponent="MIBR")
            self.assertEqual(v2["model_version"], model.V2_MODEL_VERSION)
            self.assertEqual(v2["lean"] == "OVER", v2["projection"] > 16.5)
            for k in ("kills_per_won_round", "kills_per_lost_round", "tau", "sigma_series", "exp_rounds_map"):
                self.assertIn(k, v2["drivers"])
            shown = self.service.display_drivers_v2("kills_m1", v2["drivers"])
            self.assertIn("Kills per round won / lost", shown)
            self.assertTrue(all(isinstance(x, str) for x in shown.values()))
            self.assertEqual(self.service.display_drivers_v2("kills_m1", v1["drivers"]), v1["drivers"])
            ctx = self.service.context()
            self.assertTrue(0.3 <= ctx["tau"] <= 1.5)
            offer = {"book": "underdog", "sport": "cs2", "market": "kills_m12", "player": "afro", "player_key": "afro",
                     "line": 30.5, "team": "Luminosity", "opponent": "MIBR", "start": "2026-11-20T15:00:00Z"}
            with mock.patch.object(lines, "fetch_lines", return_value=([offer], {"underdog": {"cs2_kept": 1}})):
                rep = model.run_shadow()                        # the live structure (v2)
                rep1 = model.run_shadow(structure="v1")         # the other one, in shadow
            self.assertEqual((rep["projected"], rep["logged"], rep1["logged"]), (1, 1, 1))
            versions = sorted(r["model_version"] for r in store.shadow_rows())
            self.assertEqual(versions, sorted([model.V1_MODEL_VERSION, model.V2_MODEL_VERSION]))

    def test_registry_gates_live_markets(self):
        from src import sportmodels
        with mock.patch.object(self.service, "SINCE_DAYS", 10000):
            self.assertTrue(sportmodels.live("cs2"))
            self.assertEqual(sportmodels.project("cs2", "afro", "kills_m12", 30.5), {})      # not a live market
            self.assertTrue(sportmodels.project("cs2", "afro", "kills_m1", 16.5))
            with mock.patch.dict(os.environ, {"CS2_MODEL_LIVE": "0"}):
                self.assertFalse(sportmodels.live("cs2"))
                self.assertEqual(sportmodels.project("cs2", "afro", "kills_m1", 16.5), {})
                self.assertNotIn("cs2", [c["sport"] for c in sportmodels.catalog()])
            cat = {c["sport"]: c for c in sportmodels.catalog()}
            self.assertIn("cs2", cat)                                   # other sports may be live too
            self.assertEqual([m["key"] for m in cat["cs2"]["markets"]], ["kills_m1", "hs_m1"])


# ═════════════════════════════════════════════════════════════════════════════
class ModelV2(unittest.TestCase):
    """cs2-2026.11.25-v2 (dark): the scoreline set as vectors, the series and
    closeness draws keeping the map chance, kills per won / lost round, the
    fits recovering known values, and v1 still the default everywhere."""
    REFS = Model.REFS

    def prof(self, kpr=0.75, sw=0.5):
        return dict(Model().profile(kpr), won_round_share=sw)

    def test_scoreline_matrix_rows_and_win_share(self):
        import numpy as np
        P = model.scoreline_matrix([0.2, 0.5, 0.73])
        self.assertTrue(np.allclose(P.sum(axis=1), 1.0))
        tr, orr = model._scen_arrays()
        for i, p in enumerate((0.2, 0.5, 0.73)):
            self.assertAlmostEqual(float(P[i][tr > orr].sum()), p, places=3)
        self.assertEqual(len(model.SCEN), len(model.map_scorelines(0.61)))

    def test_draws_keep_the_map_chance_and_add_stomps(self):
        import numpy as np
        tr, orr = model._scen_arrays()
        for p in (0.3, 0.5, 0.8):
            W0, P0 = model.scenario_weights(p, 0.0, 0.0)
            W, P = model.scenario_weights(p, 1.0, 1.75)
            c0, c = W0 @ P0, W @ P
            self.assertAlmostEqual(float(W.sum()), 1.0, places=9)
            self.assertAlmostEqual(float(c[tr > orr].sum()), p, places=3)
            self.assertGreater(float(c[np.abs(tr - orr) >= 8].sum()), float(c0[np.abs(tr - orr) >= 8].sum()))
            self.assertLess(float((c * (tr + orr)).sum()), float((c0 * (tr + orr)).sum()))

    def test_closeness_fit_finds_the_simulated_sd(self):
        import random
        rnd = random.Random(3)
        sc = model.SCEN

        def simulate(sd, n=1500):
            out = []
            for _ in range(n):
                p = rnd.uniform(0.25, 0.75)
                nodes = stats.logitnormal_nodes(p, sd)
                pm = rnd.choices([x for x, _ in nodes], weights=[w for _, w in nodes])[0]
                probs = model.scoreline_matrix([pm])[0]
                a, b = rnd.choices(sc, weights=list(probs))[0]
                out.append((p, a, b))
            return out
        self.assertIn(stats.fit_sigma_map(simulate(1.5), 0.0, model.scoreline_loglik), (1.25, 1.5, 1.75))
        self.assertLessEqual(stats.fit_sigma_map(simulate(0.0), 0.0, model.scoreline_loglik), 0.5)
        self.assertEqual(stats.fit_sigma_map(simulate(1.0, 100), 0.0, model.scoreline_loglik), 0.0)  # too few maps

    def test_sweep_sigma_and_tau_fits(self):
        import math
        import random
        rnd = random.Random(5)
        pairs = []
        for _ in range(2500):
            p = rnd.uniform(0.3, 0.7)
            nodes = stats.logitnormal_nodes(p, 1.0)
            pj = rnd.choices([x for x, _ in nodes], weights=[w for _, w in nodes])[0]
            a, b = rnd.random() < pj, rnd.random() < pj
            pairs.append((p, a == b))
        self.assertAlmostEqual(stats.fit_sweep_sigma(pairs), 1.0, delta=0.35)
        self.assertEqual(stats.fit_sweep_sigma([(0.5, True)] * 10), 0.0)
        log_rows = []
        for i in range(3000):
            pe = rnd.uniform(0.15, 0.85)                       # the Elo's (over-confident) chance
            true = 1 / (1 + math.exp(-0.5 * math.log(pe / (1 - pe))))
            log_rows.append((f"2026-10-{1 + i % 28:02d}T00:00:00Z", 1, 2, pe, 1.0 if rnd.random() < true else 0.0))
        self.assertAlmostEqual(stats.fit_tau(log_rows, "2026-10-01", "2026-11-01"), 0.5, delta=0.1)
        self.assertEqual(stats.fit_tau(log_rows[:50], "2026-10-01", "2026-11-01"), 1.0)

    def test_dispersion_fit_recovers_the_shared_form(self):
        import math
        import random
        rnd = random.Random(11)
        resid = []
        s2 = 0.04
        sig = math.sqrt(math.log1p(s2))
        for k in range(4000):
            u = math.exp(-0.5 * sig * sig + sig * rnd.gauss(0, 1))
            for _ in range(2):
                mu = rnd.uniform(10, 22)
                lam = u * mu
                y, L, p_ = 0, math.exp(-lam), 1.0
                while True:
                    p_ *= rnd.random()
                    if p_ <= L:
                        break
                    y += 1
                resid.append((k, y, mu))
        fd = stats.fit_dispersion(resid)
        self.assertAlmostEqual(fd["s2"], s2, delta=0.012)
        self.assertAlmostEqual(fd["d"], 1.0, delta=0.12)
        self.assertAlmostEqual(fd["bias"], 1.0, delta=0.02)

    def test_kill_pmfs_mass_means_and_widening(self):
        import numpy as np
        flat = model.kill_pmfs(1.07, 0.43, p_map=0.6, dispersion=1.1, frailty=0.0)
        wide = model.kill_pmfs(1.07, 0.43, p_map=0.6, sigma_series=1.0, sigma_map=1.75, dispersion=1.1,
                               frailty=0.03, map_mix=[(0.5, 1.05), (0.5, 0.95)])
        for pm in (flat, wide):
            k1, k2 = np.arange(len(pm["m1"])), np.arange(len(pm["m12"]))
            self.assertAlmostEqual(float(pm["m1"].sum()), 1.0, places=6)
            self.assertAlmostEqual(float(pm["m12"].sum()), 1.0, places=6)
            self.assertAlmostEqual(float((k2 * pm["m12"]).sum()), 2 * float((k1 * pm["m1"]).sum()), places=4)

        def var(p):
            k = np.arange(len(p))
            m = float((k * p).sum())
            return float((k * k * p).sum()) - m * m
        self.assertGreater(var(wide["m12"]), var(flat["m12"]))

    def test_round_rates_return_his_kpr(self):
        refs = dict(self.REFS, round={"_all": {"a": 1.4, "b": 0.6}, "entry": {"a": 1.5, "b": 0.5}})
        for sw in (0.35, 0.5, 0.65):
            A, B, a, b, s = model.round_rates(self.prof(sw=sw), refs, 0.7)
            self.assertAlmostEqual(A * s + B * (1 - s), 0.7, places=9)
            self.assertAlmostEqual(A / B, 1.4 / 0.6, places=9)
        ent = dict(self.prof(), role={"label": "entry"})
        A, B, a, b, _ = model.round_rates(ent, refs, 0.7)
        self.assertAlmostEqual(A / B, 3.0, places=9)

    def test_project_v2_and_v1_stays_the_default(self):
        prof = self.prof()
        self.assertEqual(model.STRUCTURE, "v1")
        self.assertEqual(model.MODEL_VERSION, model.V1_MODEL_VERSION)
        base = model.project(prof, "kills_m1", 15.5, refs=self.REFS, p_map=0.5, opp_factor=1.0)
        self.assertEqual(base["model_version"], model.V1_MODEL_VERSION)
        self.assertIn("win_ratio", base["inputs"])
        for mk, lines_ in (("kills_m1", (12.5, 14.5, 16.5)), ("kills_m12", (27.5, 29.5, 31.5)), ("hs_m12", (13.5, 15.5))):
            for ln in lines_:
                p = model.project(prof, mk, ln, refs=self.REFS, p_map=0.55, opp_factor=1.0, structure="v2")
                self.assertEqual(p["model_version"], model.V2_MODEL_VERSION)
                self.assertEqual(p["lean"] == "OVER", p["projection"] > ln)
                self.assertEqual(p["lean"] == "OVER", p["p_over_settled"] >= 0.5)
                cal = model.CALIB_V2.get(mk)
                self.assertEqual(p["confidence"], int(round(100 * model.calibrated(p["p_lean"], cal))))
        p = model.project(prof, "kills_m1", 15.5, refs=self.REFS, p_map=0.55, opp_factor=1.0, structure="v2")
        for k in ("kills_per_won_round", "kills_per_lost_round", "kills_map_win", "kills_map_loss", "exp_rounds_map",
                  "sigma_series", "sigma_map", "frailty_var", "dispersion"):
            self.assertIn(k, p["inputs"])
        self.assertGreater(p["inputs"]["kills_map_win"], p["inputs"]["kills_map_loss"])
        fav = model.project(prof, "kills_m1", 15.5, refs=self.REFS, p_map=0.8, opp_factor=1.0, structure="v2")
        dog = model.project(prof, "kills_m1", 15.5, refs=self.REFS, p_map=0.2, opp_factor=1.0, structure="v2")
        self.assertGreater(fav["mean"], dog["mean"])                         # more won rounds, more kills
        with self.assertRaises(ValueError):
            model.project(prof, "kills_m123", 40.5, refs=self.REFS, p_map=0.5, structure="v2")

    def test_backtest_strict_verdict_and_calibration_walk(self):
        from esports.cs2 import backtest
        self.assertEqual((backtest.proxy_line(14.2, 16.0, "l10"), backtest.proxy_line(14.2, 16.0, "blend"),
                          backtest.proxy_line(14.2, 16.0, "szn")), (14.5, 15.5, 16.5))
        self.assertEqual(backtest._norm_iso("2026-11-24T14:38:23.000+00:00"), "2026-11-24T14:38:23Z")
        import random
        rnd = random.Random(2)
        rows = []
        for i in range(6000):
            day = 1 + i % 60
            start = (f"2026-09-{day:02d}" if day <= 30 else f"2026-10-{day - 30:02d}") + "T12:00:00Z"
            p = rnd.uniform(0.52, 0.85)
            hit = rnd.random() < 0.5 + (p - 0.5) / 2                     # over-confident by half
            for rule in backtest.RULES:
                rows.append({"start": start, "match_id": i, "market": "kills_m1", "rule": rule, "line": 14.5,
                             "lean": "OVER", "p_lean": p, "p_over": p, "actual": 16 if hit else 13,
                             "proj": 15.2, "mean": 15.4, "l10avg": 14.9, "szn": 15.0, "l10_over": 6,
                             "l10_under": 4, "l10_n": 10})
        cal = backtest.calibrate_walk([r for r in rows if r["rule"] == "l10"], 28)
        first = [r for r in cal if r["start"] < "2026-09-07"]
        self.assertTrue(all(r["p_lean"] == r["p_lean_raw"] for r in first))        # nothing earlier: raw
        late = [r for r in cal if r.get("cal_b") is not None]
        self.assertTrue(late and all(r["cal_b"] < 1.0 for r in late))
        res = backtest.report(rows, holdout_from="2026-10-15", split2_from="2026-09-25", markets=("kills_m1",))
        e = res["markets"]["kills_m1"]["l10"]
        self.assertEqual(e["verdict"], bool(e["all"]["pass"] and e["split2"]["pass"] and e["holdout"]["pass"]))
        self.assertEqual(res["markets"]["kills_m1"]["strict"],
                         all(res["markets"]["kills_m1"][r]["verdict"] for r in backtest.RULES))


# ═════════════════════════════════════════════════════════════════════════════
class NameJoin(unittest.TestCase):
    PLAYERS = [
        {"id": 18452, "nickname": "ZywOo", "slug": "zywoo", "team_id": 667},
        {"id": 25998, "nickname": "m0NESY", "slug": "m0nesy", "team_id": 900},
        {"id": 2698, "nickname": "fer", "slug": "fer-2", "team_id": 10},
        {"id": 77, "nickname": "Twin", "slug": "twin", "team_id": 1},
        {"id": 78, "nickname": "Twin", "slug": "twin-2", "team_id": 2},
        {"id": 99, "nickname": "XTQZZZ", "slug": "xtqzzz", "team_id": 667, "is_coach": True},
    ]
    TEAMS = {667: {"id": 667, "name": "Vitality", "acronym": "VIT", "slug": "vitality"},
             900: {"id": 900, "name": "Falcons", "slug": "falcons"},
             1: {"id": 1, "name": "Alpha", "slug": "alpha"}, 2: {"id": 2, "name": "Bravo", "slug": "bravo"}}

    def setUp(self):
        self.idx = lines.build_index(self.PLAYERS)

    def test_exact_and_case(self):
        self.assertEqual(lines.resolve("zywoo", None, self.idx)["id"], 18452)
        self.assertEqual(lines.resolve("ZywOo", None, self.idx)["id"], 18452)

    def test_leet_and_slug_suffix(self):
        self.assertEqual(lines.resolve("MONESY", None, self.idx)["id"], 25998)
        self.assertEqual(lines.resolve("fer", None, self.idx)["id"], 2698)

    def test_ambiguity_needs_the_team(self):
        self.assertIsNone(lines.resolve("Twin", None, self.idx, self.TEAMS))
        self.assertEqual(lines.resolve("Twin", "Bravo", self.idx, self.TEAMS)["id"], 78)

    def test_combos_and_coaches_never_join(self):
        self.assertTrue(lines.is_combo("stavn + adamb"))
        self.assertIsNone(lines.resolve("stavn + adamb", None, self.idx))
        self.assertIsNone(lines.resolve("XTQZZZ", None, self.idx))

    def test_team_id_for(self):
        self.assertEqual(lines.team_id_for("VIT", self.TEAMS), 667)
        self.assertEqual(lines.team_id_for("Team Vitality", self.TEAMS), 667)   # filler words dropped
        self.assertEqual(lines.team_id_for("vitality", self.TEAMS), 667)
        self.assertIsNone(lines.team_id_for("Team", self.TEAMS))                # nothing left to match
        self.assertIsNone(lines.team_id_for("Nobody FC", self.TEAMS))

    def test_fetch_lines_keeps_cs2_and_isolates_failures(self):
        from src.books.schema import Offer
        good = types.ModuleType("src.books.fakegood")
        good.SPORTS = ("cs2",)
        good.fetch = lambda sport: [
            Offer(book="fakegood", sport="cs2", market="kills_m12", player="ZywOo", line=33.5, kind="standard"),
            Offer(book="fakegood", sport="cs2", market="assists_m12", player="ZywOo", line=8.5, kind="standard"),
            Offer(book="fakegood", sport="cs2", market="hs_m1", player="m0NESY", line=7.5, over=-115, under=-105),
        ]
        bad = types.ModuleType("src.books.fakebad")
        bad.SPORTS = ("cs2",)

        def boom(sport):
            raise RuntimeError("book down")
        bad.fetch = boom
        with mock.patch.dict(sys.modules, {"src.books.fakegood": good, "src.books.fakebad": bad}):
            offers, rep = lines.fetch_lines(("fakegood", "fakebad", "nosuchbook"))
        self.assertEqual(len(offers), 2)
        self.assertEqual({o["market"] for o in offers}, {"kills_m12", "hs_m1"})
        self.assertEqual(rep["fakegood"], {"offers": 3, "cs2_kept": 2})
        self.assertIn("book down", rep["fakebad"]["error"])
        self.assertIn("no adapter", rep["nosuchbook"]["error"])
        j = lines.join(offers + [{"player": "a + b", "market": "kills_m12", "line": 50.5}], self.idx, self.TEAMS)
        self.assertEqual(len(j["matched"]), 2)
        self.assertEqual(j["combos"], ["a + b"])


if __name__ == "__main__":
    unittest.main()
