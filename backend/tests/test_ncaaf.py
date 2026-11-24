"""NCAAF player-prop model (FREEZE_LOG 107, docs/models/INTERFACE.md).

Pins:
  * the ESPN parsers on saved, trimmed real payloads (tests/fixtures/ncaaf):
    the FBS board (an FCS opponent's game flagged fbs_game 0 from the
    conference ids it carries), the upcoming board's DraftKings line with the
    home-spread sign, a summary's box merged across categories BY KEY (passing
    "13/19", rushing, receiving), the team totals (plays = attempts + rushes),
    a 2025 summary with no line and the core API's pre-game line chosen over
    the in-game "Live Odds" feed;
  * the store against in-memory SQLite: idempotent upserts, the FBS flag and
    a stored line never cleared by a summary, a player's newest team;
  * the stats: opponent-adjusted ratings (direction, weighted mean one), the
    script mixture (weights, direction), and the walk-forward fits recovering
    known parameters (scenario multipliers, share-blowout slopes, calibration
    slope, variance function);
  * the model: the NB moments, the fair line agreeing with the settled lean at
    every whole and half line (NB and the measured shape), combos as sums,
    the terms' directions (tempo, defence, the script), the population floors,
    project()/price_board()/display_drivers() never raising;
  * the backtest: the verdict, and NO LOOK-AHEAD — rewriting every game after
    a date leaves every projection up to that date unchanged.

    cd backend && py -3 -m unittest tests.test_ncaaf -v

No network and no Postgres.
"""
import datetime as dt
import json
import math
import os
import random
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ncaaf import backtest, client, model, stats, store  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "ncaaf")


def fx(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as fh:
        return json.load(fh)


# ── a synthetic FBS league for the stats / model / backtest tests ───────────
def synth_corpus(seed=7, n_teams=8, weeks=12, start="2025-09-06", tempo_of=None, pass_d_of=None, odds=True,
                 season=2025):
    """Eight FBS teams playing weekly; nine skill players each. Team t's
    tempo multiplier is tempo_of(t), its pass-yards-allowed multiplier
    pass_d_of(t)."""
    rnd = random.Random(seed)
    tempo_of = tempo_of or (lambda t: 1.0)
    pass_d_of = pass_d_of or (lambda t: 1.0)
    teams = [{"id": t, "abbreviation": f"T{t}", "display_name": f"Team {t}", "short_name": f"Team{t}",
              "location": f"Town {t}", "nickname": "Cats", "conference_id": 5} for t in range(1, n_teams + 1)]
    games, tgs, pgs = [], [], []
    d0 = dt.date.fromisoformat(start)
    gid = 5000
    roster = [("QB1", "ds", 0.95), ("QB2", "ds", 0.05), ("RB1", "cs", 0.50), ("RB2", "cs", 0.22),
              ("WR1", "rs", 0.30), ("WR2", "rs", 0.22), ("WR3", "rs", 0.15), ("TE1", "rs", 0.12),
              ("WR4", "rs", 0.06)]
    for w in range(weeks):
        d = (d0 + dt.timedelta(days=7 * w)).isoformat()
        order = list(range(1, n_teams + 1))
        rnd.shuffle(order)
        for i in range(0, n_teams, 2):
            h, a = order[i], order[i + 1]
            gid += 1
            box = {}
            for tid, opp in ((h, a), (a, h)):
                plays = int(round(70 * tempo_of(tid) * tempo_of(opp) ** 0.5 * rnd.uniform(0.92, 1.08)))
                pr = 0.48 * rnd.uniform(0.9, 1.1)
                pa = int(round(plays * pr))
                ra = plays - pa
                cmp_ = int(round(pa * 0.62 * rnd.uniform(0.9, 1.1)))
                pyds = int(round(pa * 7.2 * pass_d_of(opp) * rnd.uniform(0.85, 1.15)))
                ryds = int(round(ra * 4.6 * rnd.uniform(0.8, 1.2)))
                pts = int(round(plays * 0.42 * rnd.uniform(0.6, 1.4)))
                box[tid] = {"game_id": gid, "team_id": tid, "opponent_id": opp, "home": 1 if tid == h else 0,
                            "neutral": 0, "season": season, "et_date": d, "pts": pts, "plays": plays,
                            "pass_att": pa, "pass_cmp": cmp_, "pass_yds": pyds, "rush_att": ra, "rush_yds": ryds}
                tgs.append(box[tid])
                for j, (nm, kind, sh) in enumerate(roster):
                    pid = tid * 100 + j
                    row = {"game_id": gid, "athlete_id": pid, "team_id": tid, "opponent_id": opp, "season": season,
                           "et_date": d, "date": d + "T17:00Z", "name": f"Player {pid}", "home": 1 if tid == h else 0,
                           "cats": ""}
                    if kind == "ds":
                        att = int(round(pa * sh))
                        c = int(round(cmp_ * sh))
                        row.update(pass_att=att, pass_cmp=c, pass_yds=int(round(pyds * sh)),
                                   pass_td=rnd.choice([0, 1, 2, 2, 3]) if sh > 0.5 else 0, cats="P")
                        if sh > 0.5:
                            row.update(rush_att=int(round(ra * 0.15)), rush_yds=int(round(ra * 0.15 * 3.0)))
                    elif kind == "cs":
                        car = max(0, int(round(ra * sh + rnd.gauss(0, 1.5))))
                        row.update(rush_att=car, rush_yds=int(round(car * 4.6 * rnd.uniform(0.6, 1.4))),
                                   rec=rnd.choice([0, 1, 1, 2]), rec_yds=rnd.choice([0, 6, 9, 15]), cats="RC")
                    else:
                        rec = max(0, int(round(cmp_ * sh + rnd.gauss(0, 1.0))))
                        row.update(rec=rec, rec_yds=int(round(rec * 12.0 * rnd.uniform(0.6, 1.4))), cats="C")
                    pgs.append(row)
            sp = round((tempo_of(a) - tempo_of(h)) * 20 - 3.0, 1)
            games.append({"id": gid, "date": d + "T17:00Z", "et_date": d, "season": season, "season_type": 2,
                          "status": "STATUS_FINAL", "completed": 1, "neutral": 0, "home_id": h, "away_id": a,
                          "home_conf": 5, "away_conf": 5, "fbs_game": 1,
                          "home_score": box[h]["pts"], "away_score": box[a]["pts"], "periods": 4,
                          "spread_home": sp if odds else None, "total": (55.5 if odds else None), "done": 1})
    return {"games": games, "team_games": tgs, "player_games": pgs, "teams": teams, "players": []}


def synth_state(**kw):
    corp = synth_corpus(**kw)
    st = stats.State({t["id"]: t for t in corp["teams"]})
    st.ingest(corp["games"], corp["team_games"], corp["player_games"])
    return st, corp


# ═════════════════════════════════════════════════════════════════════════════
class ClientParsers(unittest.TestCase):
    def test_scoreboard_fbs_flag_from_conferences(self):
        evs = {e["id"]: e for e in (client.parse_event(x) for x in fx("espn_scoreboard_2025.json")["events"])}
        osu = evs[401752912]                                       # Rutgers at Ohio State, Big Ten v Big Ten
        self.assertEqual((osu["home_id"], osu["away_id"]), (194, 164))
        self.assertEqual((osu["home_conf"], osu["away_conf"], osu["fbs_game"]), (5, 5, 1))
        self.assertEqual(osu["season"], 2025)
        self.assertEqual(osu["et_date"], "2025-11-22")
        self.assertEqual(osu["status"], "STATUS_FINAL")
        tam = evs[401752781]                                       # Samford (SoCon, FCS) at Texas A&M
        self.assertEqual((tam["home_conf"], tam["away_conf"]), (8, 29))
        self.assertEqual(tam["fbs_game"], 0)

    def test_upcoming_board_line(self):
        ev = client.parse_event(fx("espn_scoreboard_2026_upcoming.json")["events"][0])
        self.assertEqual(ev["status"], "STATUS_SCHEDULED")
        self.assertEqual((ev["home_id"], ev["away_id"]), (183, 87))   # Notre Dame at Syracuse
        self.assertEqual(ev["spread_home"], 24.5)                      # "ND -24.5": the home side +24.5
        self.assertEqual(ev["total"], 52.5)
        self.assertEqual(ev["odds_provider"], "DraftKings")

    def test_et_date_and_season(self):
        self.assertEqual(client.et_date("2025-11-23T00:30Z"), "2025-11-22")
        self.assertEqual(client.season_of_date("2026-01-19"), 2025)    # the national championship
        self.assertEqual(client.season_of_date("2025-08-23"), 2025)
        self.assertIsNone(client.et_date(None))

    def test_summary_box_merged_by_key(self):
        p = client.parse_summary(fx("espn_summary_2025.json"))
        g = p["game"]
        self.assertEqual((g["home_id"], g["away_id"]), (194, 164))
        self.assertEqual((g["home_score"], g["away_score"]), (42, 9))
        self.assertIsNone(g["spread_home"])                            # 2025 pickcenter is empty
        self.assertIsNone(g["total"])
        tg = {r["team_id"]: r for r in p["team_games"]}
        osu = tg[194]
        self.assertEqual((osu["pass_cmp"], osu["pass_att"], osu["pass_yds"]), (14, 22, 176))
        self.assertEqual((osu["rush_att"], osu["rush_yds"]), (38, 254))
        self.assertEqual(osu["plays"], 60)
        self.assertEqual(osu["top_sec"], 32 * 60 + 49)
        self.assertEqual((osu["third_conv"], osu["third_att"]), (3, 6))
        pg = {r["athlete_id"]: r for r in p["player_games"]}
        sayin = pg[5079712]
        self.assertEqual((sayin["pass_cmp"], sayin["pass_att"], sayin["pass_yds"], sayin["pass_td"]), (13, 19, 157, 2))
        self.assertIn("P", sayin["cats"])
        bo = pg[5141517]                                               # Bo Jackson: rushing + receiving + fumble
        self.assertEqual((bo["rush_att"], bo["rush_yds"], bo["rush_td"]), (19, 110, 2))
        self.assertEqual(bo["rec"], 1)
        self.assertEqual(bo["fum_lost"], 1)
        self.assertTrue(set("RCF") <= set(bo["cats"]))
        klare = pg[4833029]
        self.assertEqual((klare["rec"], klare["rec_yds"], klare["rec_td"]), (7, 105, 1))
        self.assertIsNone(klare["rush_att"])                           # absent from rushing: 0 downstream
        self.assertEqual(sum(r["pass_yds"] or 0 for r in p["player_games"] if r["team_id"] == 194), 176)

    def test_summary_2026_pickcenter_line(self):
        g = client.parse_summary(fx("espn_summary_2026.json"))["game"]
        self.assertEqual(g["spread_home"], 16.5)                       # "UGA -16.5", Georgia away at South Carolina
        self.assertEqual(g["total"], 51.5)
        self.assertEqual(g["odds_provider"], "DraftKings")

    def test_core_odds_skip_the_live_feed(self):
        o = client.parse_core_odds(fx("espn_core_odds_2025.json"))
        self.assertEqual(o["provider"], "ESPN BET")
        self.assertEqual(o["spread_home"], -28.5)                      # "OSU -28.5", Ohio State home
        self.assertEqual(o["total"], 54.5)
        live_only = {"items": [it for it in fx("espn_core_odds_2025.json")["items"]
                               if "live" in str((it.get("provider") or {}).get("name")).lower()]}
        self.assertIsNone(client.parse_core_odds(live_only)["total"])  # an in-game number is never the market

    def test_odds_sign_corrected_from_favourite_flags(self):
        o = client.parse_odds_block([{"provider": {"name": "X", "priority": 1}, "spread": 4.0, "overUnder": 50,
                                      "homeTeamOdds": {"favorite": True}}])
        self.assertEqual(o["spread_home"], -4.0)
        self.assertIsNone(client.parse_odds_block([])["spread_home"])

    def test_parsers_never_raise(self):
        self.assertEqual(client.parse_event(None), {})
        self.assertEqual(client.parse_summary({"boxscore": {}}), {})
        self.assertEqual(client.parse_summary(None), {})
        self.assertIsNone(client.parse_core_odds(None)["total"])


class Store(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(store.init("sqlite://"))

    def test_idempotent_and_flags_kept(self):
        evs = [client.parse_event(e) for e in fx("espn_scoreboard_2025.json")["events"]]
        store.save_scoreboard("2025-11-22", evs)
        p = client.parse_summary(fx("espn_summary_2025.json"))
        store.save_game(p)
        store.save_line(p["game"]["id"], client.parse_core_odds(fx("espn_core_odds_2025.json")), "core")
        c1 = store.counts()
        store.save_scoreboard("2025-11-22", evs)
        store.save_game(p)                                             # a summary without a line
        c2 = store.counts()
        self.assertEqual(c1, c2)                                       # re-running adds nothing
        g = store.rows("games", {"id": 401752912})[0]
        self.assertEqual(g["fbs_game"], 1)                             # the summary never clears the board's flag
        self.assertEqual(g["home_conf"], 5)
        self.assertEqual(g["spread_home"], -28.5)                      # ... nor the stored line
        self.assertEqual(g["odds_source"], "core")
        self.assertEqual(g["done"], 1)
        self.assertEqual(store.rows("games", {"id": 401752781})[0]["fbs_game"], 0)
        self.assertEqual(c2["player_games"], len(p["player_games"]))
        self.assertEqual(store.newest_final_date(), "2025-11-22")

    def test_player_keeps_newest_team(self):
        store.upsert("players", [{"id": 1, "name": "A B", "team_id": 5, "last_date": "2026-11-20T00:00Z"}])
        store.save_game({"game": {"id": 9, "et_date": "2025-10-01"}, "team_games": [], "teams": [],
                         "player_games": [{"athlete_id": 1, "name": "A B", "team_id": 7, "game_id": 9,
                                           "date": "2025-10-01T00:00Z"}]})
        self.assertEqual(store.rows("players", {"id": 1})[0]["team_id"], 5)

    def test_no_engine_degrades(self):
        old = store._Session
        try:
            store._Session = None
            self.assertEqual(store.rows("games"), [])
            self.assertEqual(store.upsert("games", [{"id": 1}]), 0)
            self.assertIsNone(store.newest_final_date())
        finally:
            store._Session = old


class Stats(unittest.TestCase):
    def test_ratings_direction_and_normalisation(self):
        st, _ = synth_state(tempo_of=lambda t: 1.12 if t == 1 else 1.0, pass_d_of=lambda t: 1.20 if t == 2 else 1.0)
        rt = st.ratings(2025)
        self.assertGreater(rt["plays"]["O"][1], 1.03)                  # the fast team
        self.assertGreater(rt["ypa"]["D"][2], 1.05)                    # the leaky pass defence
        self.assertGreater(stats.expected(rt, "ypa", 3, 2), stats.expected(rt, "ypa", 3, 4))
        n = rt["games"]
        mean_o = sum(rt["plays"]["O"][t] * n[t] for t in n) / sum(n.values())
        self.assertAlmostEqual(mean_o, 1.0, places=2)

    def test_script_mixture(self):
        w = stats.scenario_weights(-21.0, 16.0)
        self.assertAlmostEqual(sum(w.values()), 1.0)
        self.assertGreater(w["win_big"], w["lose_big"])
        sym = stats.scenario_weights(None)
        self.assertAlmostEqual(sym["win_big"], sym["lose_big"])
        sp = stats.SCRIPT_DEFAULT
        self.assertLess(stats.script_mult(-24.0, sp, "pr"), stats.script_mult(0.0, sp, "pr"))   # a big favourite runs
        self.assertGreater(stats.script_mult(24.0, sp, "pr"), stats.script_mult(0.0, sp, "pr"))  # a big dog throws
        self.assertEqual(stats.scenario_of(21), "win_big")
        self.assertEqual(stats.scenario_of(-3), "lose_close")

    def test_fit_scenarios_recovers_multipliers(self):
        rnd = random.Random(3)
        true = {"win_big": 0.80, "win_close": 0.95, "lose_close": 1.05, "lose_big": 1.20}
        rows = []
        for _ in range(4000):
            spread = rnd.uniform(-30, 30)
            margin = -spread + rnd.gauss(0, 15)
            s = stats.scenario_of(margin)
            rows.append({"spread": spread, "margin": margin, "pr": 0.5 * true[s] * rnd.uniform(0.95, 1.05),
                         "plays": 70.0, "pr_mean": 0.5, "plays_mean": 70.0})
        fit = stats.fit_scenarios(rows)
        for s in stats.SCENARIOS:
            self.assertAlmostEqual(fit["pr"][s], true[s], delta=0.02, msg=s)
        self.assertAlmostEqual(fit["sigma"], 15.0, delta=1.0)
        self.assertEqual(stats.fit_scenarios(rows[:20])["n"], 20)

    def test_fit_blowout_recovers_slopes(self):
        rnd = random.Random(4)
        true = {"from": 10.0, "fav_starter": -0.012, "fav_bench": 0.02, "dog_starter": -0.004, "dog_bench": 0.005}
        rows = []
        for _ in range(9000):
            mix = rnd.choice([0.0, 0.3, 0.8, 1.0])
            s, sbar = rnd.uniform(-40, 40), rnd.uniform(-20, 20)
            x, xb = stats.blow_features(s, mix, 10.0), stats.blow_features(sbar, mix, 10.0)
            f = stats.blow_factor(s, mix, true) / stats.blow_factor(sbar, mix, true)
            rows.append({"ratio": f * rnd.uniform(0.85, 1.15), "x": list(x), "xbar": list(xb), "w": 10.0})
        fit = stats.fit_blowout(rows)
        for k in ("fav_starter", "fav_bench", "dog_starter", "dog_bench"):
            self.assertAlmostEqual(fit[k], true[k], delta=0.004, msg=k)

    def test_fit_calibration_recovers_k(self):
        rnd = random.Random(5)
        rows = []
        for _ in range(6000):
            p = rnd.uniform(0.2, 0.8)
            rows.append({"p": p, "y": 1 if rnd.random() < stats.sigmoid(0.6 * stats.logit(p)) else 0})
        k, n = stats.fit_calibration(rows)
        self.assertAlmostEqual(k, 0.6, delta=0.1)
        self.assertEqual(stats.fit_calibration(rows[:50])[0], 1.0)

    def test_fit_variance_recovers_function(self):
        rnd = random.Random(11)
        rows = []
        for _ in range(20000):
            mu = rnd.uniform(20, 120)
            n = rnd.choice([4, 6, 9, 12])
            var = 6.0 * mu + 0.2 * mu * mu + 0.5 * mu * mu / n
            rows.append({"mu": mu, "y": mu + math.sqrt(var) * rnd.gauss(0, 1), "n": n})
        a, b, c, d = stats.fit_variance(rows)
        self.assertAlmostEqual(b, 0.2, delta=0.05)
        self.assertAlmostEqual(c, 0.5, delta=0.3)
        self.assertIsNone(stats.fit_variance(rows[:20]))
        # a noise floor that does not shrink with the mean (sacks): the d term
        floor = [{"mu": r["mu"] / 10.0, "y": r["mu"] / 10.0 + math.sqrt(300.0 + 4.0 * r["mu"] / 10.0) * rnd.gauss(0, 1),
                  "n": r["n"]} for r in rows]
        a2, b2, c2, d2 = stats.fit_variance(floor)
        self.assertAlmostEqual(d2, 300.0, delta=60.0)

    def test_roles_from_the_box(self):
        st, _ = synth_state()
        self.assertEqual(stats.role_of(st.players[100].season_games(2025)), "QB")
        self.assertEqual(stats.role_of(st.players[102].season_games(2025)), "RB")
        self.assertEqual(stats.role_of(st.players[104].season_games(2025)), "WR")

    def test_fcs_games_are_in_no_sample(self):
        corp = synth_corpus(weeks=6)
        corp["games"][0]["fbs_game"] = 0
        st = stats.State({t["id"]: t for t in corp["teams"]})
        st.ingest(corp["games"], corp["team_games"], corp["player_games"])
        gid = corp["games"][0]["id"]
        self.assertFalse(any(g.game_id == gid for p in st.players.values() for g in p.games))
        self.assertFalse(any(r["id"] == gid for r in st.games))


class Model(unittest.TestCase):
    def test_nb_moments(self):
        for mu, var in ((4.0, 6.0), (15.0, 40.0), (1.6, 1.8), (60.0, 1500.0)):
            pm = model.pmf(mu, var)
            m = sum(k * p for k, p in enumerate(pm))
            v = sum((k - m) ** 2 * p for k, p in enumerate(pm))
            self.assertAlmostEqual(sum(pm), 1.0, places=6)
            self.assertAlmostEqual(m, mu, delta=0.02 * mu)
            self.assertAlmostEqual(v, max(var, mu), delta=0.05 * max(var, mu))

    def _shape(self):
        rnd = random.Random(4)
        rows = []
        for _ in range(4000):
            mu = rnd.uniform(30, 120)
            var = 0.25 * mu * mu
            rows.append({"mu": mu, "var": var, "y": mu * math.exp(0.45 * rnd.gauss(0, 1) - 0.1)})   # right-skewed
        return stats.fit_shape(rows)

    def test_fair_line_agrees_with_settled_lean(self):
        rnd = random.Random(9)
        sh = self._shape()
        self.assertIsNotNone(sh)
        params = {"shape": {"rec_yds": sh}}
        for _ in range(300):
            mu = rnd.uniform(0.5, 120.0)
            var = mu * rnd.uniform(1.0, 30.0)
            for d in (model.Dist(mu, var), model.Dist(mu, var, "rec_yds", params)):
                med = model.fair_line(d)
                for line in (math.floor(mu) - 1, math.floor(mu), math.floor(mu) + 0.5, math.floor(mu) + 1,
                             round(med), math.floor(med) + 0.5):
                    if line < 0:
                        continue
                    po = model.line_probs(d, line)["p_over_settled"]
                    if abs(po - 0.5) < 1e-9:
                        continue
                    self.assertEqual(med > line, po > 0.5, (d.basis, mu, var, line, med, po))

    def test_shape_negative_mass_is_under(self):
        rows = [{"mu": 20.0, "var": 400.0, "y": 20.0 + 20.0 * z} for z in
                [random.Random(i).gauss(0, 1) for i in range(2000)]]
        sh = stats.fit_shape(rows, min_rows=500)
        d = model.Dist(5.0, 400.0, "rush_yds", {"shape": {"rush_yds": sh}})
        self.assertGreater(d.cdf(0), 0.3)                              # sacks: a third of the mass at or below 0
        lp = model.line_probs(d, 0.5)
        self.assertAlmostEqual(lp["p_over"] + lp["p_under"], 1.0, places=9)

    def test_price_consistency(self):
        out = model.price(60.0, 900.0, 55.5, k=0.8, market="rec_yds", params={})
        self.assertEqual(out["lean"], "OVER" if out["projection"] > 55.5 else "UNDER")
        self.assertAlmostEqual(out["edge"], out["projection"] - 55.5, places=2)
        self.assertLessEqual(out["p_hit"], out["p_side"] + 1e-9)
        whole = model.price(5.0, 6.0, 5.0)
        self.assertGreater(whole["p_push"], 0.0)
        self.assertNotIn("lean", model.price(5.0, 6.0, None))

    def test_core_terms_move_the_right_way(self):
        st, _ = synth_state(tempo_of=lambda t: 1.15 if t == 3 else 1.0, pass_d_of=lambda t: 1.20 if t == 4 else 1.0)
        params = model.default_params()
        qb = 100                                                       # team 1's starting quarterback
        base = model.core(st, qb, 2025, {"team": 1, "opp": 5}, params)
        fast = model.core(st, qb, 2025, {"team": 1, "opp": 3}, params)
        leaky = model.core(st, qb, 2025, {"team": 1, "opp": 4}, params)
        self.assertTrue(base and fast and leaky)
        self.assertGreater(fast["ge"]["plays"], base["ge"]["plays"])               # tempo scales volume
        self.assertGreater(leaky["factors"]["opp"]["ypa"], base["factors"]["opp"]["ypa"])   # defence scales the rate
        # the same opponent with a leakier pass defence: the rate moves, the volume never does
        st.ratings(2025)["ypa"]["D"][4] *= 1.08
        st.ge_cache.clear()
        leakier = model.core(st, qb, 2025, {"team": 1, "opp": 4}, params)
        self.assertAlmostEqual(leakier["means"]["pass_att"], leaky["means"]["pass_att"], delta=1e-9)
        self.assertGreater(leakier["means"]["pass_yds"], leaky["means"]["pass_yds"])
        fav = model.core(st, qb, 2025, {"team": 1, "opp": 5, "spread_team": -30.0, "total": 55.5}, params)
        dog = model.core(st, qb, 2025, {"team": 1, "opp": 5, "spread_team": 30.0, "total": 55.5}, params)
        self.assertLess(fav["ge"]["pass_rate"], dog["ge"]["pass_rate"])            # a big favourite runs more
        self.assertLess(fav["means"]["pass_att"], dog["means"]["pass_att"])
        none = model.core(st, qb, 2025, {"team": 1}, params)
        self.assertFalse(none["drivers"]["matchup_applied"])
        self.assertEqual(none["factors"]["opp"]["ypa"], 1.0)

    def test_combo_is_sum_of_parts(self):
        st, _ = synth_state()
        params = model.default_params()
        c = model.core(st, 100, 2025, {"team": 1, "opp": 2}, params)
        py = model.market_distribution(c, "pass_yds", st, params)[0]
        ry = model.market_distribution(c, "rush_yds", st, params)[0]
        self.assertAlmostEqual(model.market_distribution(c, "pass_rush_yds", st, params)[0], py + ry, places=6)

    def test_population_floors(self):
        st, _ = synth_state()
        params = model.default_params()
        qb = model.core(st, 100, 2025, {"team": 1, "opp": 2}, params)
        wr = model.core(st, 104, 2025, {"team": 1, "opp": 2}, params)
        backup = model.core(st, 101, 2025, {"team": 1, "opp": 2}, params)
        self.assertTrue(model.in_population(qb, "pass_yds"))
        self.assertFalse(model.in_population(qb, "rush_rec_yds"))                  # the backs' combo
        self.assertTrue(model.in_population(wr, "receptions"))
        self.assertFalse(model.in_population(wr, "pass_yds"))
        self.assertFalse(model.in_population(backup, "pass_yds"))                  # under 10 attempts a game
        thin, _ = synth_state(weeks=3)
        self.assertEqual(model.core(thin, 100, 2025, {"team": 1, "opp": 2}, params), {})   # three games

    def test_api_never_raises(self):
        self.assertEqual(model.project("Nobody", "not_a_market", 10.5), {})
        model._live.update(ctx={}, at=0.0)
        old = store._Session
        try:
            store._Session = None
            os.environ.pop("NCAAF_DB_URL", None)
            with mock.patch.object(store, "init", return_value=None):
                self.assertEqual(model.project("Somebody", "pass_yds", 230.5), {})
                self.assertEqual(model.price_board([{"player": "x", "market": "rec_yds", "line": 50.5}]), {})
                self.assertEqual(model.search("smith"), [])
                self.assertEqual(model.player_log("smith"), [])
        finally:
            store._Session = old
        self.assertEqual(model.display_drivers("pass_yds", None), {})

    def test_display_drivers_are_labelled_strings(self):
        st, _ = synth_state()
        c = model.core(st, 100, 2025, {"team": 1, "opp": 2, "spread_team": -7.0, "total": 55.5},
                       model.default_params())
        out = model.display_drivers("pass_yds", c["drivers"])
        self.assertIn("Yards per attempt (shrunk)", out)
        self.assertTrue(all(isinstance(v, str) for v in out.values()))
        self.assertIn("Yards per carry (shrunk)", model.display_drivers("rush_rec_yds", c["drivers"]))

    def test_role_groups_and_side_calibration(self):
        self.assertEqual(model.fit_key("rush_yds", "QB"), "rush_yds|qb")
        self.assertEqual(model.fit_key("rush_yds", "RB"), "rush_yds")
        self.assertEqual(model.fit_key("receptions", "RB"), "receptions|rb")
        self.assertEqual(model.fit_key("pass_yds", "QB"), "pass_yds")
        p = {"calibration": {"rec_yds": {"all": 0.9, "over": 0.5, "under": 1.1},
                             "rush_yds|qb": {"all": 0.7}}, "variance": {"rush_yds": [1, 0, 0]}}
        self.assertEqual(model.calibration_k(p, "rec_yds", side="over"), 0.5)
        self.assertEqual(model.calibration_k(p, "rec_yds", side="under"), 1.1)
        self.assertEqual(model.calibration_k(p, "rush_yds", key="rush_yds|qb", side="over"), 0.7)   # pooled
        self.assertEqual(model.calibration_k(p, "pass_yds", side="over"), 1.0)
        self.assertEqual(model._pget(p, "variance", "rush_yds", "rush_yds|qb"), [1, 0, 0])          # fallback
        over = model.price(60.0, 400.0, 50.5, {"over": 0.5, "under": 1.5})
        self.assertEqual(over["lean"], "OVER")
        self.assertAlmostEqual(over["p_hit"], stats.sigmoid(0.5 * stats.logit(over["p_side"])), places=3)
        under = model.price(40.0, 400.0, 50.5, {"over": 0.5, "under": 1.5})
        self.assertAlmostEqual(under["p_hit"], stats.sigmoid(1.5 * stats.logit(under["p_side"])), places=3)

    def test_blend_fits_recover_weights(self):
        rnd = random.Random(8)
        rows = []
        for _ in range(3000):
            mu, r, s = rnd.uniform(20, 80), rnd.uniform(20, 80), rnd.uniform(20, 80)
            rows.append({"y": mu + 0.3 * (r - mu) + 0.1 * (s - mu) + rnd.gauss(0, 10), "mu": mu, "r": r, "s": s})
        ob = stats.fit_own_blend(rows)
        self.assertAlmostEqual(ob["r"], 0.3, delta=0.05)
        self.assertAlmostEqual(ob["s"], 0.1, delta=0.05)
        self.assertEqual(stats.fit_own_blend(rows[:10]), {})
        trows = []
        for _ in range(2000):
            m, rr = rnd.uniform(20, 40), rnd.uniform(20, 40)
            a = m + 0.25 * (rr - m) + rnd.gauss(0, 2)
            trows.append({"pass_att_a": a, "pass_att_m": m, "pass_att_r": rr, "rush_att_a": m, "rush_att_m": m,
                          "rush_att_r": rr, "completions_a": a, "completions_m": m, "completions_r": rr})
        tr = stats.fit_team_recent(trows)
        self.assertAlmostEqual(tr["pass_att"], 0.25, delta=0.05)
        self.assertAlmostEqual(tr["rush_att"], 0.0, delta=0.02)
        srows = [{"a": b + 0.2 * (r - b) + rnd.gauss(0, 0.01), "b": b, "r": r, "gm": 0.15, "w": 1.0}
                 for b, r in ((rnd.uniform(0.05, 0.3), rnd.uniform(0.05, 0.3)) for _ in range(2000))]
        sb = stats.fit_share_blend(srows)
        self.assertAlmostEqual(sb["g"], 0.2, delta=0.05)
        self.assertEqual(stats.share_blend_of({"rs": {"all": {"g": 0.1}, "RB": {"g": 0.3}}}, "rs", "RB"), {"g": 0.3})
        self.assertEqual(stats.share_blend_of({"rs": {"all": {"g": 0.1}}}, "rs", "WR"), {"g": 0.1})

    def test_markets_are_the_books_keys(self):
        from src.books.schema import MARKETS
        for m in model.MARKETS:
            self.assertIn(m, MARKETS)
        self.assertEqual(set(model.LABEL), set(model.MARKETS))
        for m in model.CORE_MARKETS:
            self.assertIn(m, model.MARKETS)


class Backtest(unittest.TestCase):
    def test_verdict(self):
        rule = {"hit_model_common": 0.55, "hit_l10": 0.50, "cal_slope": 1.0, "brier_model": 0.24, "brier_l10": 0.30}
        mm = {"n": 1000, "mae_model": 30.0, "mae_recent": 32.0, "rules": {r: dict(rule) for r in backtest.RULES}}
        self.assertTrue(backtest.verdict(mm)["pass"])
        bad_c = json.loads(json.dumps(mm))
        bad_c["rules"]["c"]["hit_model_common"] = 0.49
        v = backtest.verdict(bad_c)
        self.assertFalse(v["pass"])                                    # strict: every line rule
        self.assertTrue(v["pass_min"])                                 # INTERFACE minimum: rule a only
        self.assertFalse(backtest.verdict({**mm, "mae_model": 33.0})["pass"])
        self.assertTrue(backtest.verdict({**mm, "n": 100})["thin"])

    def test_walk_forward_has_no_look_ahead(self):
        corp = synth_corpus(weeks=12)
        cut = "2025-10-18"
        a = backtest.walk(corp, verbose=False)
        corp2 = json.loads(json.dumps(corp))
        for r in corp2["player_games"]:
            if r["et_date"] > cut:
                for k in ("pass_yds", "rush_yds", "rec_yds"):
                    if r.get(k) is not None:
                        r[k] = r[k] * 3 + 7
        for r in corp2["team_games"]:
            if r["et_date"] > cut:
                r["plays"] = r["plays"] + 15
                r["pass_yds"] = r["pass_yds"] * 2
        b = backtest.walk(corp2, verbose=False)
        upto = backtest._dint(cut)
        for m in ("pass_yds", "rec_yds", "rush_yds"):
            c_a, c_b = a["cols"][m], b["cols"][m]
            idx = [i for i in range(len(c_a["date"])) if c_a["date"][i] <= upto]
            self.assertGreater(len(idx), 10, m)
            for i in idx:
                for col in ("mu", "med", "pa", "pb", "ko", "ku", "ravg", "y"):
                    self.assertEqual(c_a[col][i], c_b[col][i], (m, col, i))
            later = [i for i in range(len(c_a["date"])) if c_a["date"][i] > upto]
            self.assertTrue(any(c_a["y"][i] != c_b["y"][i] for i in later), m)   # the rewrite did land


if __name__ == "__main__":
    unittest.main()
