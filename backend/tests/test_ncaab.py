"""NCAAB player-prop model (FREEZE_LOG 107, docs/models/INTERFACE.md).

Pins:
  * the ESPN parsers on saved, trimmed real payloads (tests/fixtures/ncaab):
    the D1 scoreboard (a non-D1 opponent flagged, a cancelled game, the
    Eastern date of a 00:00Z tip), a summary's box score parsed BY KEY, DNPs,
    team totals, the college possession estimate and the DraftKings line with
    the home-spread sign;
  * the store against in-memory SQLite: idempotent upserts, the d1 flag never
    cleared by a summary, done flags, a player's newest team;
  * the stats: recency weights, opponent-adjusted ratings (direction, mean
    one, pace symmetric), the blowout curve's direction and clamp, and the
    walk-forward fits recovering known parameters (blowout slopes, the
    calibration slope, the variance function, the market weights);
  * the model: the NB pmf's moments, the fair line agreeing with the settled
    lean at every whole and half line, combos as sums, the matchup terms'
    directions, project()/price_board() never raising;
  * the backtest: the 11/03 verdict, and NO LOOK-AHEAD — rewriting every game
    after a date leaves every projection up to that date unchanged.

    cd backend && py -3 -m unittest tests.test_ncaab -v

No network and no Postgres.
"""
import json
import math
import os
import random
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ncaab import backtest, client, model, stats, store  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "ncaab")


def fx(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as fh:
        return json.load(fh)


# ── a synthetic league for the stats / model / backtest tests ───────────────
def synth_corpus(seed=7, n_teams=8, days=48, start="2025-11-03", pace_of=None, allow_of=None, odds=True):
    """Eight D1 teams playing every other day; ten players each. Team t's
    pace multiplier is pace_of(t), its points-allowed multiplier allow_of(t)."""
    import datetime as dt
    rnd = random.Random(seed)
    pace_of = pace_of or (lambda t: 1.0)
    allow_of = allow_of or (lambda t: 1.0)
    teams = [{"id": t, "abbreviation": f"T{t}", "display_name": f"Team {t}", "short_name": f"Team{t}",
              "location": f"Town {t}", "nickname": "Cats", "conference_id": 1, "d1": 1} for t in range(1, n_teams + 1)]
    games, tgs, pgs = [], [], []
    d0 = dt.date.fromisoformat(start)
    gid = 1000
    for di in range(0, days, 2):
        d = (d0 + dt.timedelta(days=di)).isoformat()
        order = list(range(1, n_teams + 1))
        rnd.shuffle(order)
        for i in range(0, n_teams, 2):
            h, a = order[i], order[i + 1]
            gid += 1
            pace = 68.0 * pace_of(h) * pace_of(a) * rnd.uniform(0.95, 1.05)
            box = {}
            for tid, opp in ((h, a), (a, h)):
                pts = int(pace * 1.03 * allow_of(opp) * rnd.uniform(0.9, 1.1))
                fga, oreb, tov, fta = 58, 10, 12, 20
                poss = fga - oreb + tov + 0.475 * fta
                scale = pace / poss
                box[tid] = {"game_id": gid, "team_id": tid, "opponent_id": opp, "home": 1 if tid == h else 0,
                            "neutral": 0, "season": 2026, "et_date": d, "pts": pts,
                            "fga": round(fga * scale), "oreb": round(oreb * scale), "tov": round(tov * scale),
                            "fta": round(fta * scale), "reb": 35, "ast": 13, "fg3a": 22, "fg3m": 8, "blk": 3,
                            "stl": 6, "minutes": 200}
                b = box[tid]
                b["poss"] = b["fga"] - b["oreb"] + b["tov"] + 0.475 * b["fta"]
                tgs.append(b)
                mins = [34, 32, 30, 28, 26, 18, 14, 10, 6, 2]
                share = [0.22, 0.18, 0.15, 0.13, 0.11, 0.08, 0.06, 0.04, 0.02, 0.01]
                for j in range(10):
                    pid = tid * 100 + j
                    pts_j = max(0, int(round(pts * share[j] + rnd.gauss(0, 2))))
                    pgs.append({"game_id": gid, "athlete_id": pid, "team_id": tid, "opponent_id": opp,
                                "season": 2026, "et_date": d, "date": d + "T23:00Z", "name": f"Player {pid}",
                                "position": "GFC"[j % 3], "starter": 1 if j < 5 else 0, "dnp": 0,
                                "minutes": mins[j], "pts": pts_j, "reb": max(0, int(rnd.gauss(5 - j * 0.4, 1.5))),
                                "ast": max(0, int(rnd.gauss(3 - j * 0.25, 1.2))), "fg3m": rnd.choice([0, 1, 1, 2]),
                                "stl": rnd.choice([0, 0, 1, 2]), "blk": rnd.choice([0, 0, 0, 1]),
                                "tov": rnd.choice([0, 1, 1, 2]), "fga": 8, "fta": 3, "home": 1 if tid == h else 0})
            sp = round((allow_of(h) - allow_of(a)) * 40 - 3.0, 1)
            games.append({"id": gid, "date": d + "T23:00Z", "et_date": d, "season": 2026, "season_type": 2,
                          "status": "STATUS_FINAL", "completed": 1, "neutral": 0, "home_id": h, "away_id": a,
                          "home_score": box[h]["pts"], "away_score": box[a]["pts"], "periods": 2,
                          "spread_home": sp if odds else None, "total": (140.5 if odds else None), "done": 1})
    return {"games": games, "team_games": tgs, "player_games": pgs, "teams": teams, "players": []}


def synth_state(**kw):
    corp = synth_corpus(**kw)
    st = stats.State({t["id"]: t for t in corp["teams"]})
    st.ingest(corp["games"], corp["team_games"], corp["player_games"])
    return st, corp


# ═════════════════════════════════════════════════════════════════════════════
class ClientParsers(unittest.TestCase):
    def test_scoreboard_events_flags_and_dates(self):
        evs = [client.parse_event(e) for e in fx("espn_scoreboard.json")["events"]]
        by = {e["id"]: e for e in evs}
        sam = by[401829435]                         # Samford v Bryan (NAIA)
        self.assertEqual((sam["home_id"], sam["away_id"]), (2535, 2081))
        teams = {t["id"]: t for t in sam["teams"]}
        self.assertEqual(teams[2535]["d1"], 1)
        self.assertEqual(teams[2081]["d1"], 0)      # no conference, inactive: not Division I
        self.assertEqual(sam["status"], "STATUS_FINAL")
        self.assertEqual(sam["et_date"], "2025-12-15")
        vcu = by[401813382]                         # tips 00:00Z on 12/16 = 7 PM ET on 12/15
        self.assertEqual(vcu["et_date"], "2025-12-15")
        self.assertEqual(by[401829375]["status"], "STATUS_CANCELED")

    def test_et_date(self):
        self.assertEqual(client.et_date("2025-12-16T00:00Z"), "2025-12-15")
        self.assertEqual(client.et_date("2025-12-16T17:00Z"), "2025-12-16")
        self.assertIsNone(client.et_date(None))

    def test_summary_box_by_key(self):
        p = client.parse_summary(fx("espn_summary.json"))
        g = p["game"]
        self.assertEqual((g["home_id"], g["away_id"]), (12, 21))          # Arizona home, SDSU away
        self.assertEqual((g["home_score"], g["away_score"]), (68, 45))
        self.assertEqual(g["spread_home"], -13.5)                         # "ARIZ -13.5"
        self.assertEqual(g["total"], 153.5)
        self.assertEqual(g["odds_provider"], "DraftKings")
        self.assertEqual(g["periods"], 2)
        self.assertEqual(g["neutral"], 1)
        tg = {r["team_id"]: r for r in p["team_games"]}
        sd = tg[21]
        self.assertEqual((sd["fgm"], sd["fga"], sd["fg3m"], sd["fg3a"], sd["ftm"], sd["fta"]), (15, 57, 1, 14, 14, 19))
        self.assertEqual(sd["pts"], 45)
        self.assertEqual(sd["opponent_id"], 12)
        self.assertAlmostEqual(sd["poss"], client.possessions(sd["fga"], sd["oreb"], sd["tov"], sd["fta"]))
        pg = {r["athlete_id"]: r for r in p["player_games"]}
        heide = pg[5176243]                                               # Miles Heide
        self.assertEqual((heide["minutes"], heide["pts"], heide["fgm"], heide["fga"], heide["ftm"], heide["fta"],
                          heide["reb"], heide["oreb"], heide["dreb"], heide["pf"]), (24, 6, 2, 6, 2, 4, 5, 2, 3, 4))
        self.assertEqual(heide["starter"], 1)
        self.assertEqual(heide["team_id"], 21)
        self.assertEqual(heide["opponent_id"], 12)
        dnp = pg[5184755]                                                 # Thokbor Majak, DNP
        self.assertEqual(dnp["dnp"], 1)
        self.assertIsNone(dnp["minutes"])
        self.assertEqual(sum(1 for r in p["player_games"] if r["dnp"]), 8)

    def test_possessions_college_coefficient(self):
        self.assertAlmostEqual(client.possessions(60, 10, 12, 20), 60 - 10 + 12 + 0.475 * 20)
        self.assertIsNone(client.possessions(60, None, 12, 20))

    def test_odds_sign_corrected_from_favourite_flags(self):
        o = client.parse_odds_block([{"provider": {"name": "X", "priority": 2}, "spread": 3.0, "overUnder": 140,
                                      "homeTeamOdds": {"favorite": True}, "awayTeamOdds": {"favorite": False}},
                                     {"provider": {"name": "DraftKings", "priority": 1}, "spread": 5.5,
                                      "overUnder": 146.5, "homeTeamOdds": {"favorite": False},
                                      "awayTeamOdds": {"favorite": True}}])
        self.assertEqual(o["provider"], "DraftKings")                     # priority 1 wins
        self.assertEqual(o["spread_home"], 5.5)                           # away favoured: home +5.5
        o2 = client.parse_odds_block([{"provider": {"name": "X", "priority": 1}, "spread": 4.0,
                                       "overUnder": 150, "homeTeamOdds": {"favorite": True}}])
        self.assertEqual(o2["spread_home"], -4.0)                         # home favourite cannot be +4
        self.assertIsNone(client.parse_odds_block([])["spread_home"])

    def test_parsers_never_raise(self):
        self.assertEqual(client.parse_event(None), {})
        self.assertEqual(client.parse_summary({"boxscore": {}}), {})
        self.assertEqual(client.parse_summary(None), {})


class Store(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(store.init("sqlite://"))

    def test_idempotent_and_d1_kept(self):
        evs = [client.parse_event(e) for e in fx("espn_scoreboard.json")["events"]]
        store.save_scoreboard("2025-12-15", evs)
        p = client.parse_summary(fx("espn_summary.json"))
        store.save_game(p)
        c1 = store.counts()
        store.save_scoreboard("2025-12-15", evs)
        store.save_game(p)
        c2 = store.counts()
        self.assertEqual(c1, c2)                                          # re-running adds nothing
        teams = store.teams()
        self.assertEqual(teams[2081]["d1"], 0)
        self.assertEqual(teams[2535]["d1"], 1)
        g = store.game_states([p["game"]["id"]])[p["game"]["id"]]
        self.assertEqual(g["done"], 1)
        self.assertEqual(c2["player_games"], len(p["player_games"]))

    def test_summary_does_not_clear_d1(self):
        store.upsert("teams", [{"id": 12, "abbreviation": "ARIZ", "conference_id": 8, "d1": 1}])
        store.save_game(client.parse_summary(fx("espn_summary.json")))
        self.assertEqual(store.teams()[12]["d1"], 1)
        self.assertEqual(store.teams()[12]["conference_id"], 8)

    def test_player_keeps_newest_team(self):
        store.upsert("players", [{"id": 1, "name": "A B", "team_id": 5, "last_date": "2026-11-20T00:00Z"}])
        store.save_game({"game": {"id": 9, "et_date": "2025-12-01"}, "team_games": [], "teams": [],
                         "player_games": [{"athlete_id": 1, "name": "A B", "team_id": 7, "game_id": 9,
                                           "date": "2025-12-01T00:00Z"}]})
        self.assertEqual(store.rows("players", {"id": 1})[0]["team_id"], 5)   # an older game does not move him

    def test_no_engine_degrades(self):
        old = store._Session
        try:
            store._Session = None
            self.assertEqual(store.rows("games"), [])
            self.assertEqual(store.upsert("games", [{"id": 1}]), 0)
        finally:
            store._Session = old


class Stats(unittest.TestCase):
    def test_recency_weights(self):
        for n in (1, 3, 10, 25):
            w = stats.recency_weights(n)
            self.assertAlmostEqual(sum(w), 1.0)
            self.assertEqual(w, sorted(w, reverse=True))                 # newest heaviest

    def test_position_group_and_minutes(self):
        self.assertEqual([stats.position_group(x) for x in ("G", "PG", "SF", "C", "F-C", "", None)],
                         ["G", "G", "F", "C", "F", "X", "X"])
        self.assertEqual(stats.game_minutes(2), 40.0)
        self.assertEqual(stats.game_minutes(4), 50.0)
        self.assertEqual(stats.game_minutes(None, 225), 45.0)

    def test_ratings_direction_and_normalisation(self):
        st, _ = synth_state(pace_of=lambda t: 1.08 if t == 1 else 1.0, allow_of=lambda t: 1.12 if t == 2 else 1.0)
        rt = st.ratings(2026)
        self.assertGreater(rt["pace"][1], 1.03)                          # the fast team
        self.assertGreater(rt["ppp"]["D"][2], 1.04)                      # the leaky defence
        n = rt["games"]
        mean_d = sum(rt["ppp"]["D"][t] * n[t] for t in n) / sum(n.values())
        self.assertAlmostEqual(mean_d, 1.0, places=2)
        self.assertGreater(stats.expected_pace(rt, 1, 3), stats.expected_pace(rt, 4, 3))

    def test_blowout_curve(self):
        bp = stats.BLOWOUT_DEFAULT
        self.assertEqual(stats.blowout_factor(None, 1.0, bp), 1.0)
        self.assertEqual(stats.blowout_factor(-6.0, 1.0, bp), 1.0)       # inside the threshold
        self.assertLess(stats.blowout_factor(-30.0, 1.0, bp), 0.86)      # starter, big favourite
        self.assertGreater(stats.blowout_factor(-30.0, 0.0, bp), 1.15)   # bench, big favourite
        self.assertLess(stats.blowout_factor(30.0, 1.0, bp), 1.0)        # starter, big underdog
        self.assertGreaterEqual(stats.blowout_factor(-400.0, 1.0, bp), stats.BLOWOUT_CLAMP[0])
        self.assertEqual([stats.minutes_role(m) for m in (8, 14, 20, 26, 34)], [0.0, 0.0, 0.5, 1.0, 1.0])

    def test_fit_blowout_recovers_slopes(self):
        # bench minutes are very noisy (3 to 21 on an 11-minute base): the fit
        # must recover the slopes' signs and sizes through noise that large
        rnd = random.Random(3)
        true = {"from": 4.0, "fav_starter": -0.012, "fav_bench": 0.015, "dog_starter": -0.005, "dog_bench": 0.004}
        rows = []
        for _ in range(12000):
            role = rnd.choice([0.0, 0.2, 0.8, 1.0])
            s = rnd.uniform(-30, 30)
            sbar = rnd.uniform(-20, 20)
            x = stats.blowout_features(s, role, 4.0)
            xb = stats.blowout_features(sbar, role, 4.0)
            f = stats.blowout_factor(s, role, true) / stats.blowout_factor(sbar, role, true)
            noise = rnd.uniform(0.5, 1.5) if role < 0.5 else rnd.uniform(0.9, 1.1)
            rows.append({"ratio": f * noise, "x": list(x), "xbar": list(xb), "w": 30 if role > 0.5 else 10})
        fit = stats.fit_blowout(rows, frm=4.0)
        self.assertEqual(fit["from"], 4.0)
        for k in ("fav_starter", "fav_bench", "dog_starter", "dog_bench"):
            self.assertAlmostEqual(fit[k], true[k], delta=0.004, msg=k)
        self.assertGreater(fit["fav_bench"], 0)
        self.assertLess(fit["fav_starter"], 0)

    def test_fit_calibration_recovers_k(self):
        rnd = random.Random(5)
        rows = []
        for _ in range(6000):
            p = rnd.uniform(0.2, 0.8)
            pt = stats.sigmoid(0.6 * stats.logit(p))
            rows.append({"p": p, "y": 1 if rnd.random() < pt else 0})
        k, n = stats.fit_calibration(rows)
        self.assertEqual(n, 6000)
        self.assertAlmostEqual(k, 0.6, delta=0.1)
        self.assertEqual(stats.fit_calibration(rows[:50])[0], 1.0)      # thin: the prior

    def test_fit_variance_recovers_function(self):
        rnd = random.Random(11)
        rows = []
        for _ in range(20000):
            mu = rnd.uniform(2, 25)
            n = rnd.choice([5, 8, 12, 20, 30])
            var = 1.8 * mu + 0.05 * mu * mu + 0.6 * mu * mu / n
            pm = model.pmf(mu, var)
            u, c, y = rnd.random(), 0.0, 0
            for k, p in enumerate(pm):
                c += p
                if c >= u:
                    y = k
                    break
            rows.append({"mu": mu, "y": y, "n": n})
        a, b, c3 = stats.fit_variance(rows)
        self.assertAlmostEqual(a, 1.8, delta=0.6)
        self.assertAlmostEqual(b, 0.05, delta=0.04)
        self.assertAlmostEqual(c3, 0.6, delta=0.35)
        self.assertIsNone(stats.fit_variance(rows[:20]))

    def test_fit_market_weights(self):
        rnd = random.Random(2)
        rows_mkt, rows_rat = [], []
        for _ in range(500):
            pr, pm = rnd.uniform(62, 74), rnd.uniform(62, 74)
            imp, ppp = rnd.uniform(60, 85), rnd.uniform(0.95, 1.15)
            rows_mkt.append({"pace": pm, "pace_ratings": pr, "pace_market": pm,
                             "sides": [(imp, ppp, imp)]})
            rows_rat.append({"pace": pr, "pace_ratings": pr, "pace_market": pm,
                             "sides": [(pr * ppp, ppp, imp)]})
        a = stats.fit_market_weights(rows_mkt)
        self.assertAlmostEqual(a["w_pace"], 1.0, places=6)
        self.assertAlmostEqual(a["w_score"], 1.0, places=6)
        b = stats.fit_market_weights(rows_rat)
        self.assertAlmostEqual(b["w_pace"], 0.0, places=6)
        self.assertLess(b["w_score"], 0.05)
        self.assertEqual(stats.fit_market_weights(rows_mkt[:10]), {})


class Model(unittest.TestCase):
    def test_pmf_moments(self):
        for mu, var in ((12.0, 30.0), (3.0, 3.0), (1.2, 2.0), (25.0, 80.0)):
            pm = model.pmf(mu, var)
            m = sum(k * p for k, p in enumerate(pm))
            v = sum((k - m) ** 2 * p for k, p in enumerate(pm))
            self.assertAlmostEqual(sum(pm), 1.0, places=6)
            self.assertAlmostEqual(m, mu, delta=0.01)
            self.assertAlmostEqual(v, max(var, mu), delta=0.05 * max(var, mu))

    def test_fair_line_agrees_with_settled_lean(self):
        rnd = random.Random(9)
        for _ in range(400):
            mu = rnd.uniform(0.3, 30.0)
            var = mu * rnd.uniform(1.0, 4.0)
            pm = model.pmf(mu, var)
            med = model.fair_line(pm)
            for line in (math.floor(mu) - 1, math.floor(mu), math.floor(mu) + 0.5, math.floor(mu) + 1,
                         round(med), math.floor(med) + 0.5):
                if line < 0:
                    continue
                po = model.line_probs(pm, line)["p_over_settled"]
                if abs(po - 0.5) < 1e-9:
                    continue
                self.assertEqual(med > line, po > 0.5, (mu, var, line, med, po))

    def test_price_consistency(self):
        out = model.price(14.0, 40.0, 12.5, k=0.8)
        self.assertEqual(out["lean"], "OVER" if out["projection"] > 12.5 else "UNDER")
        self.assertAlmostEqual(out["edge"], out["projection"] - 12.5, places=2)
        self.assertGreaterEqual(out["confidence"], 50)
        self.assertLessEqual(out["p_hit"], out["p_side"] + 1e-9)          # k < 1 pulls toward 50
        whole = model.price(5.0, 6.0, 5.0)
        self.assertGreater(whole["p_push"], 0.0)
        self.assertAlmostEqual(whole["p_over"] + whole["p_under"] + whole["p_push"], 1.0, places=3)
        self.assertNotIn("lean", model.price(5.0, 6.0, None))

    def test_core_terms_move_the_right_way(self):
        st, corp = synth_state(pace_of=lambda t: 1.10 if t == 3 else 1.0, allow_of=lambda t: 1.15 if t == 4 else 1.0)
        params = model.default_params()
        pid = 100                                                          # team 1's top starter
        base = model.core(st, pid, 2026, {"team": 1, "opp": 5}, params)
        fast = model.core(st, pid, 2026, {"team": 1, "opp": 3}, params)
        leaky = model.core(st, pid, 2026, {"team": 1, "opp": 4}, params)
        self.assertTrue(base and fast and leaky)
        self.assertGreater(fast["factors"]["pace"], base["factors"]["pace"])
        self.assertGreater(leaky["factors"]["opp"]["pts"], base["factors"]["opp"]["pts"])
        blow = model.core(st, pid, 2026, {"team": 1, "opp": 5, "spread_team": -28.0}, params)
        self.assertLess(blow["minutes"], base["minutes"])                 # a starter on a big favourite sits
        bench = model.core(st, 107, 2026, {"team": 1, "opp": 5, "spread_team": -28.0}, params)
        bench0 = model.core(st, 107, 2026, {"team": 1, "opp": 5}, params)
        self.assertGreater(bench["minutes"], bench0["minutes"])           # ... and the bench plays
        none = model.core(st, pid, 2026, {"team": 1}, params)
        self.assertEqual(none["factors"]["pace"], 1.0)                    # no opponent: no matchup term
        self.assertFalse(none["drivers"]["matchup_applied"])

    def test_measured_shape(self):
        rnd = random.Random(4)
        rows = []
        for _ in range(6000):
            mu = rnd.uniform(6, 25)
            var = 3.0 * mu
            y = max(0, int(round(mu + math.sqrt(var) * rnd.gauss(0, 1))))   # near-symmetric "points"
            rows.append({"mu": mu, "var": var, "y": y})
        sh = stats.fit_shape(rows)
        self.assertIsNotNone(sh)
        self.assertEqual(len(sh["bands"]), stats.SHAPE_BANDS)
        zq = stats.shape_band(sh, 15.0)
        self.assertAlmostEqual(stats.shape_cdf(zq[50 + 1], zq), 0.5, places=6)   # index 51 = the 50th pct
        self.assertEqual(stats.shape_cdf(-99, zq), 0.0)
        self.assertEqual(stats.shape_cdf(99, zq), 1.0)
        pm = model.shape_pmf(15.0, 45.0, sh)
        self.assertAlmostEqual(sum(pm), 1.0, places=6)
        mean = sum(k * p for k, p in enumerate(pm))
        self.assertAlmostEqual(mean, 15.0, delta=0.6)
        # less skewed than the NB with the same mean and variance: its median sits nearer the mean
        self.assertGreater(model.fair_line(pm), model.fair_line(model.pmf(15.0, 45.0)))
        for line in (12, 12.5, 14, 14.5, 15, 15.5, 17.5):
            med, po = model.fair_line(pm), model.line_probs(pm, line)["p_over_settled"]
            if abs(po - 0.5) > 1e-9:
                self.assertEqual(med > line, po > 0.5, line)
        self.assertIsNone(stats.fit_shape(rows[:100]))
        params = {"shape": {"points": sh}}
        self.assertEqual(model.dist_pmf(15.0, 45.0, "points", params), pm)
        self.assertEqual(model.dist_pmf(4.0, 6.0, "rebounds", params), model.pmf(4.0, 6.0))   # counts keep the NB
        self.assertEqual(model.dist_pmf(15.0, 45.0, "points", {}), model.pmf(15.0, 45.0))

    def test_calibration_by_experience_bucket(self):
        self.assertEqual([model.cal_bucket(n) for n in (3, 9, 10, 19, 20, 33)],
                         ["lt10", "lt10", "10-19", "10-19", "20+", "20+"])
        p = {"calibration": {"points": {"all": 0.9, "lt10": 0.8, "20+": 1.05}, "threes": 1.1}}
        self.assertEqual(model.calibration_k(p, "points", 6), 0.8)
        self.assertEqual(model.calibration_k(p, "points", 12), 0.9)       # bucket not fitted: the pooled k
        self.assertEqual(model.calibration_k(p, "points", 25), 1.05)
        self.assertEqual(model.calibration_k(p, "threes", 25), 1.1)       # an older params file
        self.assertEqual(model.calibration_k(p, "assists", 25), 1.0)
        self.assertEqual(model.calibration_k({}, "points", 5), 1.0)

    def test_combo_is_sum_of_parts(self):
        st, _ = synth_state()
        params = model.default_params()
        c = model.core(st, 101, 2026, {"team": 1, "opp": 2}, params)
        parts = [model.market_distribution(c, m, st, params)[0] for m in ("points", "rebounds", "assists")]
        pra = model.market_distribution(c, "pts_reb_ast", st, params)[0]
        self.assertAlmostEqual(pra, sum(parts), places=6)

    def test_thin_player_not_priced(self):
        st, corp = synth_state(days=4)                                    # two games each
        self.assertEqual(model.core(st, 100, 2026, {"team": 1, "opp": 2}, model.default_params()), {})

    def test_api_never_raises(self):
        self.assertEqual(model.project("Nobody", "not_a_market", 10.5), {})
        model._live.update(ctx={}, at=0.0)
        old = store._Session
        try:
            store._Session = None
            os.environ.pop("NCAAB_DB_URL", None)
            with mock.patch.object(store, "init", return_value=None):
                self.assertEqual(model.project("Somebody", "points", 10.5), {})
                self.assertEqual(model.price_board([{"player": "x", "market": "points", "line": 3.5}]), {})
                self.assertEqual(model.search("smith"), [])
                self.assertEqual(model.player_log("smith"), [])
        finally:
            store._Session = old

    def test_markets_are_the_books_keys(self):
        from src.books.schema import MARKETS
        for m in model.MARKETS:
            self.assertIn(m, MARKETS)


class Backtest(unittest.TestCase):
    def test_verdict(self):
        mm = {"n": 1000, "mae_model": 4.0, "mae_l10": 4.2, "hit_model_common": 0.53, "hit_l10": 0.50,
              "cal_slope": 1.0, "brier_model": 0.24, "brier_l10": 0.30}
        self.assertTrue(backtest.verdict(mm)["pass"])
        self.assertFalse(backtest.verdict({**mm, "cal_slope": 0.7})["pass"])
        self.assertFalse(backtest.verdict({**mm, "hit_model_common": 0.49})["pass"])
        self.assertFalse(backtest.verdict({**mm, "mae_model": 4.3})["pass"])
        self.assertTrue(backtest.verdict({**mm, "n": 100})["thin"])

    def test_walk_forward_has_no_look_ahead(self):
        corp = synth_corpus(days=60)
        cut = "2025-12-10"
        a = backtest.walk(corp, verbose=False)
        # rewrite every box after the cut: points x3, minutes shuffled
        corp2 = json.loads(json.dumps(corp))
        for r in corp2["player_games"]:
            if r["et_date"] > cut:
                r["pts"] = r["pts"] * 3 + 7
                r["minutes"] = max(1, 40 - r["minutes"])
        for r in corp2["team_games"]:
            if r["et_date"] > cut:
                r["pts"] = r["pts"] * 2
        b = backtest.walk(corp2, verbose=False)
        c_a, c_b = a["cols"]["points"], b["cols"]["points"]
        upto = backtest._dint(cut)
        idx = [i for i in range(len(c_a["date"])) if c_a["date"][i] <= upto]
        self.assertGreater(len(idx), 50)
        for i in idx:
            for col in ("mu", "med", "p", "k", "l10", "y"):
                self.assertEqual(c_a[col][i], c_b[col][i], (col, i))
        later = [i for i in range(len(c_a["date"])) if c_a["date"][i] > upto]
        self.assertTrue(any(c_a["y"][i] != c_b["y"][i] for i in later))   # the rewrite did land


if __name__ == "__main__":
    unittest.main()
