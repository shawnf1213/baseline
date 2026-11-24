"""Valorant model package (esports/val) — offline.

Pins:
  * the bo3.gg Valorant parsers on saved, trimmed real payloads
    (tests/fixtures/val): the list page with teams and tournament, one
    match's maps with all ten players (agent role ids, head HITS), the lineup
    that maps Riot accounts to bo3 players, an unparsed match;
  * the store on in-memory SQLite: one match written and re-written without
    duplicates, rounds won / lost on each player's side, unlinked accounts
    under -vlr id, readiness stamp, the shadow log;
  * the Valorant scorelines: first to 13, overtime win-by-two (14-12, 15-13,
    never 13-12 or 16-12), the set sums to 1, the closed-form map-win chance
    agrees with the table, the race inverts;
  * the kills mixture: NB rows are core.odds', mass and means hold, maps 1-2
    is two maps, the series draw widens maps 1-2, won rounds weigh more than
    lost ones, the lean agrees with the fair line, calibration shrinks;
  * the stats: the round-level Poisson fit, role rates, level shrinkage, role
    mix, map factors, the Elo book and its temperature, the sweep sd, the
    dispersion / frailty moments, match values;
  * the name join and the interface (project / price_board / search /
    player_log / display_drivers / ready), and the registry gating once the
    lead repoints "val" to esports.val.service.

    cd backend && py -3 -m unittest tests.test_esports_val -v

No network and no Postgres.
"""
import json
import math
import os
import random
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from esports.val import backtest, client, lines, model, stats, store  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "val")


def fx(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as fh:
        return json.load(fh)


def parsed_match():
    row = client.parse_match(fx("bo3_val_match_row.json"))
    maps = client.parse_match_stats(fx("bo3_val_players_stats.json"), row)
    names = client.parse_lineup(fx("bo3_val_lineup.json"))
    return row, maps, names


# ═════════════════════════════════════════════════════════════════════════════
class ClientParsers(unittest.TestCase):
    def test_map_key(self):
        self.assertEqual(client.map_key("/Game/Maps/Jam/Jam"), "lotus")
        self.assertEqual(client.map_key("/Game/Maps/Plummet/Plummet"), "summit")
        self.assertEqual(client.map_key("/Game/Maps/Triad/Triad"), "haven")
        self.assertEqual(client.map_key("/Game/Maps/Newmap/Newmap"), "newmap")       # unknown passes through
        self.assertEqual(client.map_key(None, {"slug": "Lotus"}), "lotus")
        self.assertEqual(client.map_key(None), "")

    def test_parse_list_page(self):
        js = fx("bo3_val_matches.json")
        rows = [client.parse_match(r) for r in js["results"]]
        self.assertEqual(len(rows), 3)
        r = rows[1]
        self.assertEqual((r["id"], r["tier"], r["bo_type"]), (134946, "a", 3))
        self.assertEqual({t["name"] for t in r["teams"]}, {"Fire Flux Esports", "Trigon Titans"})
        self.assertIn("Kickoff", r["tournament"])

    def test_parse_match_stats_maps_and_players(self):
        row, maps, names = parsed_match()
        self.assertEqual([g["number"] for g in maps], [1, 2])
        m1 = maps[0]
        self.assertEqual((m1["map"], m1["winner_team_id"], m1["rounds"]), ("summit", 6987, 21))
        self.assertEqual((m1["team1_id"], m1["team1_rounds"], m1["team2_rounds"]), (6987, 13, 8))
        self.assertEqual(maps[1]["map"], "lotus")
        self.assertEqual(len(m1["players"]), 10)
        p = next(x for x in m1["players"] if x["vlr_player_id"] == 22511)
        self.assertEqual((p["kills"], p["deaths"], p["assists"], p["headshots"]), (21, 13, 14, 19))
        self.assertEqual((p["agent_id"], p["role_id"], p["role"]), (11, 4, "controller"))     # Harbor
        self.assertAlmostEqual(p["acs"], 5771 / 21)
        self.assertTrue(p["won"])
        roles = {x["role"] for g in maps for x in g["players"]}
        self.assertEqual(roles, {"duelist", "initiator", "controller", "sentinel"})

    def test_roles_match_the_agents(self):
        # bo3's role ids, checked against the agents in the fixture
        _, maps, _ = parsed_match()
        seen = {(x["agent_id"], x["role"]) for g in maps for x in g["players"]}
        for agent, role in seen:
            name = client.AGENTS.get(agent)
            if name in ("Raze", "Neon", "Waylay", "Jett", "Yoru"):
                self.assertEqual(role, "duelist", name)
            if name in ("Harbor", "Omen", "Viper", "Astra"):
                self.assertEqual(role, "controller", name)
            if name in ("Sage", "Chamber", "Cypher", "Killjoy"):
                self.assertEqual(role, "sentinel", name)
            if name in ("Fade", "Skye", "Sova"):
                self.assertEqual(role, "initiator", name)

    def test_parse_lineup(self):
        names = client.parse_lineup(fx("bo3_val_lineup.json"))
        self.assertEqual(len(names), 10)
        s = names[22517]
        self.assertEqual((s["player_id"], s["nickname"], s["slug"], s["team_id"]), (52699, "s0pp", "s0pp", 6987))
        self.assertEqual(s["game_name"], "EF s0pp")

    def test_unparsed_match_has_no_players(self):
        maps = client.parse_match_stats(fx("bo3_val_players_stats_waiting.json"))
        self.assertEqual(len(maps), 2)
        self.assertTrue(all(not g["players"] for g in maps))
        self.assertEqual(client.parse_match_stats(None), [])

    def test_matches_page_asks_for_valorant(self):
        with mock.patch.object(client, "_get", return_value=fx("bo3_val_matches.json")) as g:
            rows, total = client.matches_page("finished", ("s", "a"), after="2026-11-20T00:00:00Z")
        params = g.call_args[0][1]
        self.assertEqual(params["filter[matches.discipline_id][eq]"], 2)
        self.assertEqual(params["with"], "teams,tournament")
        self.assertEqual(params["filter[matches.start_date][gt]"], "2026-11-20T00:00:00Z")
        self.assertEqual((len(rows), total), (3, 15393))

    def test_get_never_raises(self):
        from src.books import http
        with mock.patch.object(http, "get_json", side_effect=http.Blocked("challenge")):
            self.assertIsNone(client._get("/matches"))
        with mock.patch.object(http, "get_json", side_effect=RuntimeError("boom")):
            self.assertIsNone(client._get("/matches"))
        with mock.patch.object(client, "_get", return_value=None):
            self.assertEqual(client.match_stats(1), [])
            self.assertEqual(client.lineup(1), {})


# ═════════════════════════════════════════════════════════════════════════════
class Store(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(store.init("sqlite://"))

    def test_save_match_counts_and_idempotent(self):
        row, maps, names = parsed_match()
        w = store.save_match(row, maps, names)
        self.assertEqual(w["player_maps"], 20)
        c = store.counts()
        self.assertEqual((c["matches"], c["maps"], c["player_maps"], c["players"], c["teams"]), (1, 2, 20, 10, 2))
        ms = store.match_state(134945)
        self.assertEqual((ms["maps_total"], ms["maps_loaded"], ms["done"], ms["attempts"]), (2, 2, 1, 1))
        store.save_match(row, maps, names)
        self.assertEqual(store.counts(), c)
        self.assertEqual(store.match_state(134945)["attempts"], 2)
        store.save_match(row, maps, names, count_attempt=False)
        self.assertEqual(store.match_state(134945)["attempts"], 2)

    def test_player_rows_carry_rounds_role_and_opponent(self):
        row, maps, names = parsed_match()
        store.save_match(row, maps, names)
        s0pp = store.player_maps(player_id=52699)
        self.assertEqual(len(s0pp), 2)
        r = [x for x in s0pp if x["number"] == 1][0]
        self.assertEqual((r["map"], r["team_id"], r["opponent_id"], r["won"]), ("summit", 6987, 9593, 1))
        self.assertEqual((r["team_rounds"], r["opp_rounds"], r["rounds"]), (13, 8, 21))
        self.assertEqual((r["role"], r["nickname"]), ("sentinel", "s0pp"))
        loser = [x for x in store.all_player_maps() if x["team_id"] == 9593 and x["number"] == 1][0]
        self.assertEqual((loser["team_rounds"], loser["opp_rounds"], loser["won"]), (8, 13, 0))

    def test_unlinked_account_is_negative(self):
        row, maps, names = parsed_match()
        names = {k: v for k, v in names.items() if k != 22511}
        store.save_match(row, maps, names)
        self.assertEqual(len(store.player_maps(player_id=-22511)), 2)
        self.assertEqual(store.player_id_for(22517, names), 52699)

    def test_stamp_and_unparsed(self):
        self.assertEqual(store.stamp()[0], 0)
        m = client.parse_match(fx("bo3_val_matches.json")["results"][1])
        maps = client.parse_match_stats(fx("bo3_val_players_stats_waiting.json"), m)
        store.save_match(m, maps, {})
        self.assertEqual(store.match_state(m["id"])["done"], 0)
        n, newest = store.stamp()
        self.assertEqual((n, newest), (2, None))                # maps stored, none with player rows
        row, maps2, names = parsed_match()
        store.save_match(row, maps2, names)
        self.assertTrue(store.stamp()[1].startswith("2026-11-24T15:41"))

    def test_shadow_log_unique_and_graded(self):
        r = {"slate_date": "2026-11-24", "book": "underdog", "player": "s0pp", "player_key": "s0pp",
             "market": "kills_m12", "line": 33.5, "mean": 34.1, "p_over": 0.56, "p_under": 0.44, "p_push": 0.0,
             "lean": "OVER", "model_version": model.MODEL_VERSION, "inputs": {"a": 1}}
        self.assertEqual(store.log_shadow([r]), 1)
        self.assertEqual(store.log_shadow([r]), 0)
        rows = store.shadow_rows("2026-11-24")
        self.assertEqual((rows[0]["sport"], rows[0]["result"]), ("val", "PENDING"))
        self.assertTrue(store.grade_shadow(rows[0]["id"], 40))
        self.assertEqual(store.shadow_rows("2026-11-24")[0]["result"], "W")

    def test_no_engine_degrades(self):
        with mock.patch.object(store, "_Session", None):
            self.assertEqual(store.upsert("teams", [{"id": 1}]), 0)
            self.assertEqual(store.player_maps(1), [])
            self.assertEqual(store.stamp(), (0, None))
            self.assertEqual(store.log_shadow([{"x": 1}]), 0)


# ═════════════════════════════════════════════════════════════════════════════
class Scorelines(unittest.TestCase):
    def test_set_sums_to_one_and_closed_form(self):
        for q in (0.2, 0.35, 0.5, 0.57, 0.66, 0.8):
            pr = model.scoreline_probs(q)
            self.assertAlmostEqual(sum(pr), 1.0, places=12)
            pw = sum(p for (a, b), p in zip(model.SCEN, pr) if a > b)
            self.assertAlmostEqual(pw, model.p_map_from_q(q), places=10)
        self.assertAlmostEqual(model.p_map_from_q(0.5), 0.5, places=12)

    def test_valorant_overtime_is_win_by_two(self):
        scores = set(model.SCEN)
        for s in ((13, 0), (13, 11), (14, 12), (15, 13), (16, 14), (19, 17), (11, 13), (12, 14)):
            self.assertIn(s, scores)
        for s in ((13, 12), (16, 12), (13, 13), (16, 13), (19, 15)):     # CS2's MR3 blocks end 16-12 / 19-15
            self.assertNotIn(s, scores)
        q = 0.55
        self.assertEqual(model.scoreline_prob(q, 13, 12), 0.0)
        self.assertEqual(model.scoreline_prob(q, 16, 12), 0.0)
        # exact entries agree with the table, and the OT terms are T (2qp)^j q^2
        tie = math.comb(24, 12) * q ** 12 * (1 - q) ** 12
        self.assertAlmostEqual(model.scoreline_prob(q, 14, 12), tie * q * q, places=14)
        self.assertAlmostEqual(model.scoreline_prob(q, 15, 13), tie * 2 * q * (1 - q) * q * q, places=14)
        for (a, b), p in list(zip(model.SCEN, model.scoreline_probs(q)))[:30]:
            self.assertAlmostEqual(model.scoreline_prob(q, a, b), p, places=13)
        # an overtime that runs past the table still has its exact probability
        self.assertGreater(model.scoreline_prob(0.5, 30, 28), 0.0)

    def test_race_inverts_and_closeness(self):
        for p in (0.1, 0.3, 0.5, 0.75, 0.9):
            self.assertAlmostEqual(model.p_map_from_q(model.q_for_pmap(p)), p, places=4)
        even = model.expected_rounds(model.map_scorelines(0.5))
        lop = model.expected_rounds(model.map_scorelines(0.65))
        self.assertGreater(even, lop)
        self.assertGreater(even, 22.0)

    def test_scenario_weights_keep_the_map_chance(self):
        for ss, sm in ((0.0, 0.0), (0.9, 0.0), (0.9, 1.0)):
            sw = model.scenario_weights(0.7, ss, sm)
            self.assertAlmostEqual(sum(w for w, _ in sw), 1.0, places=9)
            pw = sum(w * sum(p for (a, b), p in zip(model.SCEN, probs) if a > b) for w, probs in sw)
            self.assertAlmostEqual(pw, 0.7, delta=0.003)
        # the closeness draw makes stomps and overtimes more common
        def stat(sm):
            sw = model.scenario_weights(0.6, 0.0, sm)
            ot = sum(w * sum(p for (a, b), p in zip(model.SCEN, probs) if a + b > 24) for w, probs in sw)
            st = sum(w * sum(p for (a, b), p in zip(model.SCEN, probs) if abs(a - b) >= 8) for w, probs in sw)
            return ot, st
        self.assertGreater(stat(1.2)[1], stat(0.0)[1])
        self.assertTrue(math.isfinite(model.scoreline_logprob(0.6, 0.5, 0.5, 13, 9)))
        self.assertLess(model.scoreline_logprob(0.6, 0.5, 0.5, 13, 12), -15)          # not a Valorant score

    def test_vectorised_loglik_matches_the_scalar_one(self):
        sample = [(0.62, 13, 9), (0.3, 7, 13), (0.5, 14, 12), (0.81, 13, 2), (0.45, 16, 18), (0.55, 13, 12)]
        for ss, sm in ((0.0, 0.0), (0.9, 0.0), (0.9, 1.3)):
            scalar = sum(model.scoreline_logprob(p, ss, sm, a, b) for p, a, b in sample)
            self.assertAlmostEqual(model.scoreline_loglik(sample, ss, sm), scalar, places=6)
        # the fit picks a closeness sd from a grid; scores drawn at one q per map give ~0
        rng = random.Random(11)
        maps = []
        for _ in range(600):
            q = model.q_for_pmap(0.5)
            a = b = 0
            while True:
                if rng.random() < q:
                    a += 1
                else:
                    b += 1
                if (max(a, b) >= 13 and abs(a - b) >= 2) or (max(a, b) == 13 and min(a, b) <= 11):
                    break
            maps.append((0.5, a, b))
        self.assertLessEqual(stats.fit_sigma_map(maps, 0.0, loglik=model.scoreline_loglik), 0.5)


class KillsModel(unittest.TestCase):
    RATES = stats.DEFAULT_ROLE_RATES

    def prof(self, level=1.0, mix=None):
        return {"level": level, "role_mix": mix or {"duelist": 1.0}, "role": "duelist", "maps": 40}

    def test_nb_matrix_is_core_odds(self):
        from core.odds import nb_pmf
        for mu, d in ((12.3, 1.35), (0.0, 1.4), (5.0, 1.0), (31.7, 2.1)):
            row = model._nb_matrix([mu], d, 60)[0]
            for k in (0, 1, 5, 12, 30, 60):
                self.assertAlmostEqual(row[k], nb_pmf(k, mu, d), places=12)

    def test_frailty_nodes_mean_one(self):
        nodes = model.frailty_nodes(0.04)
        self.assertAlmostEqual(sum(v for _, v in nodes), 1.0, places=9)
        self.assertAlmostEqual(sum(u * v for u, v in nodes), 1.0, places=6)
        self.assertAlmostEqual(sum((u - 1) ** 2 * v for u, v in nodes), 0.04, delta=0.002)
        self.assertEqual(model.frailty_nodes(0.0), [(1.0, 1.0)])

    def test_mass_means_and_maps_1_2(self):
        pm = model.kill_pmfs(0.9, 0.45, p_map=0.55, sigma_series=0.8, sigma_map=0.8, dispersion=1.2, frailty=0.02)
        self.assertAlmostEqual(sum(pm["m1"]), 1.0, places=6)
        self.assertAlmostEqual(sum(pm["m12"]), 1.0, places=6)
        m1 = sum(k * p for k, p in enumerate(pm["m1"]))
        m12 = sum(k * p for k, p in enumerate(pm["m12"]))
        self.assertAlmostEqual(m12, 2 * m1, places=4)

    def test_series_draw_widens_maps_1_2(self):
        def var(ss, s2):
            pm = model.kill_pmfs(0.9, 0.45, p_map=0.6, sigma_series=ss, sigma_map=0.0, dispersion=1.2, frailty=s2)
            mu = sum(k * p for k, p in enumerate(pm["m12"]))
            return sum((k - mu) ** 2 * p for k, p in enumerate(pm["m12"]))
        self.assertGreater(var(1.0, 0.0), var(0.0, 0.0))
        self.assertGreater(var(0.0, 0.05), var(0.0, 0.0))

    def test_won_rounds_weigh_more(self):
        # a favourite wins more rounds: more kills for the same per-round rates
        fav = model.project(self.prof(), "kills_m12", 33.5, rates=self.RATES, p_map=0.8, calib={})
        dog = model.project(self.prof(), "kills_m12", 33.5, rates=self.RATES, p_map=0.2, calib={})
        self.assertGreater(fav["mean"], dog["mean"])
        self.assertGreater(fav["inputs"]["kills_map_win"], fav["inputs"]["kills_map_loss"])
        # a duelist out-frags a controller of the same level
        duel = model.project(self.prof(mix={"duelist": 1.0}), "kills_m1", 16.5, rates=self.RATES, p_map=0.5, calib={})
        ctrl = model.project(self.prof(mix={"controller": 1.0}), "kills_m1", 16.5, rates=self.RATES, p_map=0.5,
                             calib={})
        self.assertGreater(duel["mean"], ctrl["mean"])

    def test_lean_agrees_with_the_fair_line_and_pushes(self):
        for mk, lns in (("kills_m1", (12.5, 15, 16.5, 18, 20.5)), ("kills_m12", (28.5, 31, 33.5, 36, 40.5))):
            for ln in lns:
                p = model.project(self.prof(), mk, ln, rates=self.RATES, p_map=0.55, calib={})
                self.assertEqual(p["lean"] == "OVER", p["projection"] > ln or
                                 (p["projection"] == ln and p["p_over_settled"] >= 0.5), (mk, ln))
                self.assertEqual(p["lean"] == "OVER", p["p_over_settled"] >= 0.5, (mk, ln))
                self.assertAlmostEqual(p["p_over"] + p["p_under"] + p["p_push"], 1.0, places=3)
                if float(ln).is_integer():
                    self.assertGreater(p["p_push"], 0.0)
                else:
                    self.assertEqual(p["p_push"], 0.0)

    def test_unknown_market_and_calibration(self):
        with self.assertRaises(ValueError):
            model.project(self.prof(), "hs_m12", 10.5, rates=self.RATES, p_map=0.5)
        cal = {"a": 0.0, "b": 0.7}
        self.assertLess(model.calibrated(0.70, cal), 0.70)
        self.assertAlmostEqual(model.calibrated(0.62, None), 0.62)
        p = model.project(self.prof(), "kills_m12", 33.5, rates=self.RATES, p_map=0.5, calib=cal)
        self.assertEqual(p["confidence"], int(round(100 * model.calibrated(p["p_lean"], cal))))


# ═════════════════════════════════════════════════════════════════════════════
def prow(pid, game, match, number, kills, tr=13, orr=9, role="duelist", mp="lotus", team=1, opp=2,
         date="2026-11-10T12:00:00Z", won=None):
    return {"player_id": pid, "game_id": game, "match_id": match, "number": number, "kills": kills,
            "team_rounds": tr, "opp_rounds": orr, "rounds": tr + orr, "role": role, "map": mp, "team_id": team,
            "opponent_id": opp, "date": date, "won": (1 if tr > orr else 0) if won is None else won, "acs": 200.0}


class Stats(unittest.TestCase):
    def test_poisson2_recovers_rates(self):
        rng = random.Random(7)
        xs, ys = [], []
        for _ in range(4000):
            tr, orr = rng.randint(3, 16), rng.randint(3, 16)
            mu = 1.0 * tr + 0.5 * orr
            # Poisson draw by inversion
            k, p, u = 0, math.exp(-mu), rng.random()
            c = p
            while u > c:
                k += 1
                p *= mu / k
                c += p
            xs.append((tr, orr))
            ys.append(k)
        a, b = stats.fit_poisson2(xs, ys)
        self.assertAlmostEqual(a, 1.0, delta=0.04)
        self.assertAlmostEqual(b, 0.5, delta=0.04)

    def test_role_rates_and_defaults(self):
        rows = [prow(1, g, g, 1, 20 if g % 2 else 14, tr=13, orr=8 if g % 2 else 13) for g in range(300)]
        rr = stats.role_rates(rows)
        self.assertEqual(rr["duelist"]["n"], 300)
        self.assertEqual(rr["sentinel"]["w"], stats.DEFAULT_ROLE_RATES["sentinel"]["w"])   # too few rows

    def test_level_shrinks_and_mix(self):
        rates = stats.DEFAULT_ROLE_RATES
        hot = [prow(1, g, g, 1, 30) for g in range(3)]
        lv = stats.level(hot, rates)
        self.assertGreater(lv["raw"], lv["level"])
        self.assertGreater(lv["level"], 1.0)
        mix = stats.role_mix([prow(1, 1, 1, 1, 10, role="controller")] * 3 + [prow(1, 2, 2, 1, 10, role="duelist")])
        self.assertEqual(stats.main_role(mix), "controller")
        self.assertAlmostEqual(sum(mix.values()), 1.0)

    def test_level_split_follows_his_own_rounds(self):
        rates = stats.DEFAULT_ROLE_RATES
        w, l = rates["duelist"]["w"], rates["duelist"]["l"]
        # an entry who frags 20% above his role in won rounds and 30% below in lost ones
        rows = [prow(1, g, g, 1, round(1.2 * w * tr + 0.7 * l * orr), tr=tr, orr=orr)
                for g, (tr, orr) in enumerate([(13, 5), (8, 13), (13, 9), (11, 13), (13, 3), (6, 13)] * 10)]
        lam = stats.level(rows, rates)["level"]
        a, b = stats.level_split(rows, rates, lam, k_split=12)
        self.assertGreater(a, lam + 0.02)                  # toward 1.2, shrunk toward his overall level
        self.assertLess(b, lam - 0.03)                     # toward 0.7
        a0, b0 = stats.level_split(rows, rates, lam, k_split=0.01)
        self.assertAlmostEqual(a0, 1.2, delta=0.05)        # unshrunk, the split is recovered
        self.assertAlmostEqual(b0, 0.7, delta=0.05)
        prof = stats.profile(rows, rates, k_split=12)
        self.assertGreater(prof["level_w"], prof["level_l"])
        self.assertEqual(stats.profile(rows, rates)["level_w"], stats.profile(rows, rates)["level"])

    def test_map_factors_average_one(self):
        rates = stats.DEFAULT_ROLE_RATES
        rows = ([prow(1, g, g, 1, 24, mp="lotus") for g in range(20)]
                + [prow(1, 100 + g, 100 + g, 1, 14, mp="haven") for g in range(20)])
        mf = stats.map_factors(rows, rates, 1.0)
        self.assertGreater(mf["lotus"]["factor"], 1.0)
        self.assertLess(mf["haven"]["factor"], 1.0)
        self.assertAlmostEqual(stats.expected_map_factor(mf, {"lotus": 0.5, "haven": 0.5}), 1.0, delta=0.02)
        self.assertEqual(stats.expected_map_factor(mf, None), 1.0)

    def test_elo_book_and_tau(self):
        maps = [{"begin_at": "2026-11-01T10:00:00Z", "team1_id": 1, "team2_id": 2, "winner_team_id": 1, "id": 1},
                {"begin_at": "2026-11-01T11:00:00Z", "team1_id": 1, "team2_id": 2, "winner_team_id": 1, "id": 2}]
        elo = stats.EloBook().feed(maps)
        self.assertEqual(elo.at(1, "2026-11-01T09:00:00Z"), stats.ELO_BASE)
        self.assertGreater(elo.at(1, "2026-11-01T10:30:00Z"), stats.ELO_BASE)
        self.assertLess(elo.at(1, "2026-11-01T10:30:00Z"), elo.at(1))
        self.assertEqual(elo.maps_before(1, "2026-11-01T10:30:00Z"), 1)
        self.assertAlmostEqual(stats.p_map_elo(1600, 1400), 1 / (1 + 10 ** (-0.5)), places=9)
        self.assertLess(stats.p_map_elo(1600, 1400, tau=0.7), stats.p_map_elo(1600, 1400))
        self.assertEqual(stats.fit_tau(elo, "2026-01-01", "2027-01-01"), 1.0)            # too few maps
        self.assertLess(stats.opponent_factor_elo(1700, gamma=0.3), 1.0)
        self.assertEqual(stats.opponent_factor_elo(3000, gamma=0.3), stats.OPP_CLAMP[0])
        self.assertEqual(stats.opponent_factor_elo(1700), 1.0)              # off in production (OPP_GAMMA 0)

    def test_sweep_sigma(self):
        even = [(0.5, i % 2 == 0) for i in range(400)]                      # 50% sweeps = independent
        self.assertEqual(stats.fit_sweep_sigma(even), 0.0)
        heavy = [(0.5, i % 10 < 7) for i in range(400)]                     # 70% sweeps
        self.assertGreater(stats.fit_sweep_sigma(heavy), 0.5)
        self.assertEqual(stats.fit_sweep_sigma(heavy[:50]), 0.0)            # too few series

    def test_dispersion_moments(self):
        rng = random.Random(3)
        resid = []
        for s in range(3000):
            u = math.exp(rng.gauss(0, 0.2) - 0.02)
            for g in range(2):
                mu = 16.0
                lam = mu * u
                k, p, x = 0, math.exp(-lam), rng.random()
                c = p
                while x > c:
                    k += 1
                    p *= lam / k
                    c += p
                resid.append(((s,), k, mu))
        fd = stats.fit_dispersion(resid)
        self.assertAlmostEqual(fd["s2"], math.exp(0.04) - 1, delta=0.012)
        self.assertAlmostEqual(fd["d"], 1.0, delta=0.15)

    def test_match_values(self):
        rows = [prow(1, 10, 100, 1, 20, date="2026-11-01T00:00:00Z"), prow(1, 11, 100, 2, 10, date="2026-11-01T01:00:00Z"),
                prow(1, 12, 101, 1, 18, date="2026-11-05T00:00:00Z", opp=3)]
        self.assertEqual([v["value"] for v in stats.match_values(rows, "kills_m12")], [30])
        self.assertEqual([v["value"] for v in stats.match_values(rows, "kills_m1")], [18, 20])
        h = stats.hits(rows, "kills_m1", 19.5)
        self.assertEqual((h["n"], h["over"], h["under"]), (2, 1, 1))


# ═════════════════════════════════════════════════════════════════════════════
class NameJoin(unittest.TestCase):
    PLAYERS = [{"id": 52699, "nickname": "s0pp", "slug": "s0pp", "team_id": 6987, "game_name": "EF s0pp"},
               {"id": 41210, "nickname": "Ryu", "slug": "ktrs-ryu", "team_id": 25874, "game_name": "505 Ryu2"},
               {"id": 777, "nickname": "Ryu", "slug": "ryu-2", "team_id": 9, "game_name": "OLD Ryu"},
               {"id": 40705, "nickname": "Javiierh", "slug": "javiierh", "team_id": 25874, "game_name": "505 JAVIIERH"}]
    TEAMS = {6987: {"id": 6987, "name": "Eternal Fire", "slug": "eternal-fire-1"},
             25874: {"id": 25874, "name": "505", "slug": "fiveofive"}, 9: {"id": 9, "name": "Old Team", "slug": "old"},
             10427: {"id": 10427, "name": "Contra", "slug": "contra"}}

    def setUp(self):
        self.idx = lines.build_index(self.PLAYERS, {52699: "2026-11-24T00:00:00Z", 41210: "2026-11-20T00:00:00Z",
                                                    777: "2025-12-01T00:00:00Z", 40705: "2026-11-22T00:00:00Z"})

    def test_exact_leet_and_handle(self):
        self.assertEqual(lines.resolve("s0pp", None, self.idx)["id"], 52699)
        self.assertEqual(lines.resolve("SOPP", None, self.idx)["id"], 52699)          # leet fold
        self.assertEqual(lines.resolve("Ryu2", None, self.idx)["id"], 41210)          # in-game handle

    def test_ambiguity_team_then_activity(self):
        self.assertEqual(lines.resolve("Ryu", "505", self.idx, self.TEAMS)["id"], 41210)
        self.assertEqual(lines.resolve("Ryu", None, self.idx, self.TEAMS, now_iso="2026-11-24T00:00:00Z")["id"], 41210)
        stale = lines.build_index(self.PLAYERS)
        self.assertIsNone(lines.resolve("Ryu", None, stale, self.TEAMS))              # no activity info: unpriced
        self.assertIsNone(lines.resolve("a + b", None, self.idx))

    def test_team_id_for(self):
        self.assertEqual(lines.team_id_for("505", self.TEAMS), 25874)
        self.assertEqual(lines.team_id_for("Eternal Fire Esports", self.TEAMS), 6987)
        self.assertEqual(lines.team_id_for("Contra", self.TEAMS), 10427)
        self.assertIsNone(lines.team_id_for("Nobody", self.TEAMS))

    def test_fetch_lines_keeps_valorant_and_isolates_failures(self):
        from src.books.schema import Offer
        good = types.ModuleType("src.books.fakegood")
        good.SPORTS = ("val",)
        good.fetch = lambda sport: [
            Offer(book="fakegood", sport="val", market="kills_m12", player="s0pp", line=33.5, over=-110, under=-110),
            Offer(book="fakegood", sport="val", market="hs_m12", player="s0pp", line=12.5, kind="standard"),
        ]
        bad = types.ModuleType("src.books.fakebad")
        bad.SPORTS = ("val",)

        def boom(sport):
            raise RuntimeError("book down")
        bad.fetch = boom
        with mock.patch.dict(sys.modules, {"src.books.fakegood": good, "src.books.fakebad": bad}):
            offers, rep = lines.fetch_lines(("fakegood", "fakebad"))
        self.assertEqual([o["market"] for o in offers], ["kills_m12"])
        self.assertIn("book down", rep["fakebad"]["error"])


# ═════════════════════════════════════════════════════════════════════════════
class Service(unittest.TestCase):
    """The interface over a synthetic store: s0pp (6987) against 9593."""

    def setUp(self):
        from esports.val import service
        self.service = service
        store.init("sqlite://")
        rows, maps, matches = [], [], []
        for mid in range(1, 25):
            day = f"2026-11-{mid % 23 + 1:02d}"
            matches.append({"id": mid, "start": f"{day}T10:00:00.000+00:00", "bo_type": 3, "tier": "a",
                            "team1_id": 6987, "team2_id": 9593, "team1_score": 2, "team2_score": mid % 2,
                            "done": 1})
            for num in (1, 2):
                gid = mid * 10 + num
                won = (mid + num) % 3 != 0
                tr, orr = (13, 7 + mid % 5) if won else (6 + mid % 6, 13)
                d = f"{day}T{10 + num:02d}:05:00.000+00:00"
                maps.append({"id": gid, "match_id": mid, "number": num, "map": "lotus" if num == 1 else "haven",
                             "begin_at": d, "team1_id": 6987, "team2_id": 9593, "team1_rounds": tr,
                             "team2_rounds": orr, "rounds": tr + orr, "winner_team_id": 6987 if won else 9593,
                             "loser_team_id": 9593 if won else 6987, "stats_loaded": 1})
                rows.append({"game_id": gid, "player_id": 52699, "vlr_player_id": 22517, "match_id": mid,
                             "number": num, "map": maps[-1]["map"], "date": d, "nickname": "s0pp", "team_id": 6987,
                             "opponent_id": 9593, "won": 1 if won else 0, "rounds": tr + orr, "team_rounds": tr,
                             "opp_rounds": orr, "kills": 12 + (mid * 7 + num) % 9, "role": "sentinel", "role_id": 3,
                             "agent_id": 5, "acs": 210.0})
        store.upsert("matches", matches)
        store.upsert("maps", maps)
        store.upsert("player_maps", rows)
        store.upsert("players", [{"id": 52699, "vlr_player_id": 22517, "nickname": "s0pp", "slug": "s0pp",
                                  "team_id": 6987, "game_name": "EF s0pp"}])
        store.upsert("teams", [{"id": 6987, "name": "Eternal Fire"}, {"id": 9593, "name": "Misa Esports"}])
        self.now = __import__("datetime").datetime(2026, 11, 25, tzinfo=__import__("datetime").timezone.utc)
        self.ctx = service.build_context(store.all_player_maps(), store.rows("maps"), store.rows("matches"),
                                         store.teams(), store.players(), self.now)
        service._ctx.update(at=1e18, data=self.ctx)                 # the cached context, never rebuilt here
        self.addCleanup(lambda: service._ctx.update(at=0.0, data=None))

    def test_project_interface(self):
        p = self.service.project("s0pp", "kills_m12", 33.5, team="Eternal Fire", opponent="Misa Esports")
        self.assertEqual((p["player"], p["player_id"], p["market"], p["line"]), ("s0pp", 52699, "kills_m12", 33.5))
        for k in ("projection", "projection_mean", "p_over", "p_under", "p_push", "lean", "confidence", "edge",
                  "drivers", "games", "model_version"):
            self.assertIn(k, p)
        self.assertEqual(p["lean"] == "OVER", p["projection"] > 33.5)
        self.assertTrue(p["drivers"]["opponent_matched"])
        self.assertEqual(p["drivers"]["role"], "sentinel")
        self.assertEqual(len(p["games"]), 20)
        bare = self.service.project("s0pp", "kills_m1", None)
        self.assertNotIn("lean", bare)
        self.assertIn("projection", bare)
        self.assertEqual(self.service.project("nobody", "kills_m12", 33.5), {})
        self.assertEqual(self.service.project("s0pp", "hs_m12", 12.5), {})
        unmatched = self.service.project("s0pp", "kills_m12", 33.5, opponent="Nobody FC")
        self.assertFalse(unmatched["drivers"]["opponent_matched"])

    def test_board_search_log_display(self):
        b = self.service.price_board([{"player": "s0pp", "player_key": "s0pp", "market": "kills_m12", "line": 33.5,
                                       "opponent": "Misa Esports"},
                                      {"player": "x", "player_key": "x", "market": "kills_m12", "line": 10.5}])
        self.assertEqual(set(b), {("s0pp", "kills_m12")})
        self.assertEqual(b[("s0pp", "kills_m12")]["prop"], "Kills Maps 1-2")
        self.assertEqual(self.service.search("s0")[0]["name"], "s0pp")
        lg = self.service.player_log("s0pp")
        self.assertEqual(len(lg), 20)
        self.assertEqual(lg[0]["agents"], ["Chamber", "Chamber"])
        p = self.service.project("s0pp", "kills_m12", 33.5, opponent="Misa Esports")
        disp = self.service.display_drivers("kills_m12", p["drivers"])
        self.assertIn("Kills per round won / lost", disp)
        self.assertIn("Team win chance per map", disp)
        self.assertTrue(all(isinstance(v, str) for v in disp.values()))

    def test_shadow_log_and_grade(self):
        offer = {"book": "underdog", "sport": "val", "market": "kills_m12", "player": "s0pp", "player_key": "s0pp",
                 "line": 30.5, "team": "Eternal Fire", "opponent": "Misa Esports", "start": "2026-11-10T15:00:00Z"}
        with mock.patch.object(lines, "fetch_lines", return_value=([offer], {"underdog": {"val_kept": 1}})):
            rep = self.service.run_shadow()
        self.assertEqual((rep["offers"], rep["projected"], rep["logged"]), (1, 1, 1))
        row = store.shadow_rows()[0]
        self.assertEqual((row["sport"], row["player_id"], row["market"], row["result"]), ("val", 52699, "kills_m12",
                                                                                          "PENDING"))
        import datetime as _dt

        class _D(_dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return _dt.datetime(2026, 11, 12, tzinfo=_dt.timezone.utc)
        with mock.patch.object(self.service._dt, "datetime", _D):
            g = self.service.grade_pending()
        self.assertEqual(g["graded"], 1)
        self.assertIn(store.shadow_rows()[0]["result"], ("W", "L", "PUSH"))

    def test_stale_player_is_not_priced(self):
        for when, priced in ((self.now.replace(year=2027, month=2), True),     # an off-season gap: still priced
                             (self.now.replace(year=2027, month=6), False)):   # past STALE_DAYS (150)
            ctx = self.service.build_context(store.all_player_maps(), store.rows("maps"), store.rows("matches"),
                                             store.teams(), store.players(), when)
            self.assertEqual(bool(self.service.project_ctx(ctx, "s0pp", "kills_m12", 33.5)), priced, when)

    def test_ready_reads_the_newest_map(self):
        self.service._ready_memo.update(at=0.0, ok=False)
        self.addCleanup(lambda: self.service._ready_memo.update(at=0.0, ok=False))
        import datetime as _dt
        fake_now = _dt.datetime(2026, 11, 26, tzinfo=_dt.timezone.utc)

        class _D(_dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return fake_now
        with mock.patch.object(self.service._dt, "datetime", _D):
            self.assertTrue(self.service.ready())
        self.service._ready_memo.update(at=0.0, ok=False)
        with mock.patch.object(store, "stamp", return_value=(10, "2026-10-01T00:00:00Z")):
            self.assertFalse(self.service.ready())

    def test_registry_gating_once_repointed(self):
        from src import sportmodels
        reg = dict(sportmodels.REGISTRY["val"], module="esports.val.service")
        with mock.patch.dict(sportmodels.REGISTRY, {"val": reg}), \
                mock.patch.dict(sportmodels._mods, {}, clear=False), \
                mock.patch.object(self.service, "LIVE_MARKETS", ("kills_m12",)), \
                mock.patch.object(self.service, "ready", return_value=True):
            sportmodels._mods.pop("val", None)
            sportmodels._fail.pop("val", None)
            with mock.patch.dict(os.environ, {"VAL_MODEL_LIVE": "0"}):
                self.assertEqual(sportmodels.project("val", "s0pp", "kills_m12", 33.5), {})
            with mock.patch.dict(os.environ, {"VAL_MODEL_LIVE": "1"}):
                p = sportmodels.project("val", "s0pp", "kills_m12", 33.5, opponent="Misa Esports")
                self.assertTrue(p)
                self.assertIn("Kills per round won / lost", p["drivers"])          # display_drivers applied
                self.assertIn("level", p["drivers_raw"])
                self.assertEqual(sportmodels.project("val", "s0pp", "kills_m1", 16.5), {})   # not a live market
            sportmodels._mods.pop("val", None)


# ═════════════════════════════════════════════════════════════════════════════
class BacktestHelpers(unittest.TestCase):
    def test_half_and_lines(self):
        self.assertEqual((backtest.half(14.2), backtest.half(14.9), backtest.half(0.3)), (14.5, 14.5, 0.5))
        self.assertEqual(backtest.proxy_line(30.0, 34.0, "l10"), 30.5)
        self.assertEqual(backtest.proxy_line(30.0, 34.0, "blend"), 32.5)
        self.assertEqual(backtest.proxy_line(30.0, 34.0, "szn"), 34.5)

    def test_calibration_fit_halves_an_overconfident_model(self):
        rows = []
        for j in range(8):
            p = 0.52 + 0.04 * j
            hits = round(1000 * (0.5 + (p - 0.5) / 2))
            rows += [{"p_lean": p, "lean": "OVER", "line": 10.5, "actual": 11 if i < hits else 10}
                     for i in range(1000)]
        cal = backtest.fit_calibration(rows)
        self.assertTrue(0.35 < cal["b"] < 0.65, cal)

    def test_norm_iso(self):
        self.assertEqual(backtest._norm_iso("2026-11-24T14:38:23.000+00:00"), "2026-11-24T14:38:23Z")


if __name__ == "__main__":
    unittest.main()
