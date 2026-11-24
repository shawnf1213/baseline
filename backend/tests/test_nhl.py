"""NHL projection model (docs/models/INTERFACE.md, FREEZE_LOG 107).

Pins:
  * the client's parsers on trimmed real payloads (tests/fixtures/nhl): the
    boxscore (TOI to minutes, F/D groups, a dressed backup who never played
    dropped, goalie shots against apart from team SOG), a schedule week, a
    score day, the stats API's name pages, the landing page; and the
    transport: retried with back-off, a 404 is an answer, a bot challenge is
    never pursued, nothing raises;
  * the store on SQLite: a boxscore written twice adds nothing (idempotent),
    full names replace boxscore placeholders, readers return newest first;
    the backfill resumes (a finished game is never fetched twice);
  * the State: exponentially weighted means, opponent allowances, the arena
    factor's direction, games missed, season averages with last season as
    the opening-night fallback;
  * the model: NB vectors sum to one; the mid-p median agrees with the
    settled probabilities at every x.5 and whole line (the lean can never
    contradict the projection); points = goals + assists; calibration is
    monotone and symmetric; project() returns the INTERFACE keys, never
    raises and returns {} on garbage; price_board's shape; search and
    player_log;
  * the backtest's helpers: proxy lines, L10 lean ties, the calibration
    slope fit, the vectorised NB log pmf against core.odds.nb_pmf.

    cd backend && py -3 -m unittest tests.test_nhl -v

No network and no Postgres.
"""
import json
import math
import os
import random
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

from nhl import backfill, backtest, client, model, stats, store  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "nhl")


def fx(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as fh:
        return json.load(fh)


# ── a small synthetic league for the State / model tests ─────────────────────
TEAMS = ("AAA", "BBB", "CCC", "DDD")
NAMES = {"AAA": "Alpha", "BBB": "Bravo", "CCC": "Charlie", "DDD": "Delta"}


def synth_league(n_days=26, seed=7, hit_arena="AAA", hit_mult=1.6):
    """Four teams, round-robin pairings every day; six skaters (4 F, 2 D) and
    two goalies each. `hit_arena`'s scorer credits hit_mult x the hits."""
    rng = random.Random(seed)
    games, sk, gk = [], [], []
    pairings = [(("AAA", "BBB"), ("CCC", "DDD")), (("AAA", "CCC"), ("BBB", "DDD")), (("AAA", "DDD"), ("BBB", "CCC"))]
    gid = 2025020001
    for day in range(n_days):
        date = f"2025-{10 + day // 28:02d}-{1 + day % 28:02d}"
        for a, b in pairings[day % 3]:
            home, away = (a, b) if day % 2 == 0 else (b, a)
            g = {"id": gid, "season": 20252026, "game_type": 2, "date": date, "start_utc": f"{date}T23:00:00Z",
                 "state": "OFF", "home": home, "away": away, "neutral_site": 0, "done": 1}
            sog = {}
            for team, opp in ((home, away), (away, home)):
                ti = TEAMS.index(team)
                tot = 0
                for j in range(6):
                    pid = 8000000 + ti * 100 + j
                    d = j >= 4
                    toi = (21.0 if d else 17.0 - j) + rng.uniform(-2, 2)
                    s = rng.choice([0, 1, 1, 2, 2, 3, 4]) + (1 if j == 0 else 0)
                    goals = 1 if rng.random() < 0.1 * s else 0
                    ast = rng.choice([0, 0, 0, 1, 1, 2]) if not d else rng.choice([0, 0, 0, 1])
                    hits = rng.choice([0, 1, 1, 2, 3])
                    if home == hit_arena:
                        hits = int(round(hits * hit_mult))
                    sk.append({"game_id": gid, "player_id": pid, "date": date, "season": 20252026, "team": team,
                               "opponent": opp, "home": 1 if team == home else 0, "position": "D" if d else "C",
                               "pos_group": "D" if d else "F", "name_short": f"P. {NAMES[team]}{j}", "toi": toi,
                               "sog": s, "goals": goals, "assists": ast, "points": goals + ast, "hits": hits,
                               "blocks": rng.choice([0, 1, 2, 3]) if d else rng.choice([0, 0, 1])})
                    tot += s
                sog[team] = tot
            for team, opp in ((home, away), (away, home)):
                ti = TEAMS.index(team)
                gpid = 8000000 + ti * 100 + 8 + (day % 4 == 3)
                sa = sog[opp]
                ga = sum(r["goals"] for r in sk if r["game_id"] == gid and r["team"] == opp)
                gk.append({"game_id": gid, "player_id": gpid, "date": date, "season": 20252026, "team": team,
                           "opponent": opp, "home": 1 if team == home else 0, "name_short": f"G. {NAMES[team]}",
                           "toi": 60.0, "starter": 1, "decision": "W", "shots_against": sa, "saves": sa - ga,
                           "goals_against": ga})
            games.append(g)
            gid += 1
    players = []
    for ti, t in enumerate(TEAMS):
        for j in range(6):
            players.append({"id": 8000000 + ti * 100 + j, "name": f"Player {NAMES[t]}{j}", "position": "D" if j >= 4 else "C",
                            "team": t})
        for j in (8, 9):
            players.append({"id": 8000000 + ti * 100 + j, "name": f"Goalie {NAMES[t]}{j}", "position": "G", "team": t})
    return games, sk, gk, players


def load_synth(**kw):
    """Bind the store to a fresh in-memory DB holding the synthetic league."""
    store.init("sqlite://")
    games, sk, gk, players = synth_league(**kw)
    store.upsert("games", games)
    store.upsert("player_games", sk)
    store.upsert("goalie_games", gk)
    store.upsert("teams", [{"abbrev": t, "team_id": i + 1, "common_name": NAMES[t] + "s", "place_name": NAMES[t] + "ville"}
                           for i, t in enumerate(TEAMS)])
    store.save_names(players, source="stats")
    stats.clear_cache()
    model._idx.update(stamp="reset", at=0.0, players={})
    return games, sk, gk, players


# ═════════════════════════════════════════════════════════════════════════════
class ClientParsers(unittest.TestCase):
    def test_toi_and_groups(self):
        self.assertAlmostEqual(client.toi_minutes("14:38"), 14 + 38 / 60)
        self.assertEqual(client.toi_minutes("00:00"), 0.0)
        self.assertEqual(client.toi_minutes(None), 0.0)
        self.assertEqual([client.pos_group(c) for c in ("C", "L", "R", "D", "G")], ["F", "F", "F", "D", "G"])

    def test_boxscore(self):
        box = client.parse_boxscore(fx("boxscore.json"))
        g = box["game"]
        self.assertEqual((g["id"], g["season"], g["game_type"], g["date"]), (2026020373, 20262027, 2, "2026-11-22"))
        self.assertEqual((g["home"], g["away"], g["last_period"]), ("NYR", "CAR", "REG"))
        self.assertEqual((g["home_sog"], g["away_sog"]), (27, 41))
        self.assertEqual(len(box["skaters"]), 10)            # 3 F + 2 D per side in the fixture
        staal = [r for r in box["skaters"] if r["player_id"] == 8473533][0]
        self.assertEqual((staal["team"], staal["opponent"], staal["home"], staal["pos_group"]), ("CAR", "NYR", 0, "F"))
        self.assertAlmostEqual(staal["toi"], 14 + 38 / 60, places=3)
        self.assertEqual(sorted({r["pos_group"] for r in box["skaters"]}), ["D", "F"])
        # the dressed backups (toi 00:00) are not appearances
        self.assertEqual(len(box["goalies"]), 2)
        garand = [r for r in box["goalies"] if r["team"] == "NYR"][0]
        self.assertEqual((garand["starter"], garand["shots_against"], garand["saves"], garand["ev_sa"]), (1, 40, 36, 35))
        # team SOG (41) includes the empty-net shot; the goalie faced 40
        self.assertEqual(g["away_sog"] - garand["shots_against"], 1)
        self.assertIsNone(client.parse_boxscore({}))
        self.assertIsNone(client.parse_boxscore(None))

    def test_schedule_and_score(self):
        wk = client.parse_schedule_week(fx("schedule_week.json"))
        self.assertTrue(wk["games"])
        g = wk["games"][0]
        self.assertTrue(g["id"] and g["date"] and g["home"] and g["away"])
        self.assertEqual(wk["next"], "2026-11-23")
        self.assertEqual(wk["season_start"], "2026-09-29")
        sd = client.parse_score_day(fx("score_day.json"))
        self.assertEqual(sd[0]["date"], "2026-11-22")
        self.assertEqual(sd[0]["state"], "OFF")

    def test_names(self):
        sk = client.parse_skater_summary(fx("skater_summary.json"))
        self.assertTrue(all(r["id"] and r["name"] and " " in r["name"] for r in sk))
        gk = client.parse_goalie_summary(fx("goalie_summary.json"))
        self.assertTrue(all(r["position"] == "G" for r in gk))
        ld = client.parse_landing(fx("landing.json"))
        self.assertEqual((ld["id"], ld["name"], ld["team"]), (8478427, "Sebastian Aho", "CAR"))

    def test_transport_retries_and_never_raises(self):
        from src.books import http as H
        calls = {"n": 0}

        def flaky(*a, **k):
            calls["n"] += 1
            if calls["n"] < 3:
                raise H.Unavailable("api-web.nhle.com: HTTP 503")
            return {"ok": 1}
        with mock.patch.object(H, "get_json", side_effect=flaky), mock.patch.object(client.time, "sleep"):
            self.assertEqual(client._get("https://api-web.nhle.com/v1/x"), {"ok": 1})
        self.assertEqual(calls["n"], 3)
        with mock.patch.object(H, "get_json", side_effect=H.Unavailable("x: HTTP 404")) as m, \
                mock.patch.object(client.time, "sleep"):
            self.assertIsNone(client._get("https://api-web.nhle.com/v1/y"))
            self.assertEqual(m.call_count, 1)                 # a 404 is not retried
        with mock.patch.object(H, "get_json", side_effect=H.Blocked("challenge")) as m, \
                mock.patch.object(client.time, "sleep"):
            self.assertIsNone(client._get("https://api-web.nhle.com/v1/z"))
            self.assertEqual(m.call_count, 1)                 # never pursued
        with mock.patch.object(H, "get_json", side_effect=RuntimeError("boom")), mock.patch.object(client.time, "sleep"):
            self.assertIsNone(client._get("https://api-web.nhle.com/v1/w"))


class Store(unittest.TestCase):
    def setUp(self):
        store.init("sqlite://")

    def test_idempotent_box_and_names(self):
        box = client.parse_boxscore(fx("boxscore.json"))
        a = store.save_box(box)
        self.assertEqual((a["player_games"], a["goalie_games"], a["games"]), (10, 2, 1))
        before = store.counts()
        store.save_box(box)
        self.assertEqual(store.counts()["player_games"], before["player_games"])
        self.assertEqual(store.counts()["games"], 1)
        self.assertEqual(store.game_state(2026020373)["done"], 1)
        self.assertEqual(store.game_state(2026020373)["attempts"], 2)
        # placeholder names, then the full name replaces them
        p = [x for x in store.players() if x["id"] == 8473533][0]
        self.assertEqual((p["name"], p["source"]), ("J. Staal", "boxscore"))
        store.save_names([{"id": 8473533, "name": "Jordan Staal", "position": "C"}])
        p = [x for x in store.players() if x["id"] == 8473533][0]
        self.assertEqual((p["name"], p["player_key"], p["team"]), ("Jordan Staal", "jordan staal", "CAR"))
        self.assertNotIn(8473533, store.unnamed_player_ids())
        self.assertEqual(store.stamp(), (1, "2026-11-22"))

    def test_readers_newest_first(self):
        load_synth(n_days=12)
        rows = store.player_rows(8000000)
        self.assertEqual(len(rows), 12)
        self.assertGreater(rows[0]["date"], rows[-1]["date"])
        self.assertEqual(len(store.games()), 24)
        self.assertEqual(store.games()[0]["date"], "2025-10-01")

    def test_no_engine_degrades(self):
        with mock.patch.object(store, "_Session", None):
            self.assertEqual(store.rows("games"), [])
            self.assertEqual(store.upsert("games", [{"id": 1}]), 0)
            self.assertEqual(store.counts(), {})


class Backfill(unittest.TestCase):
    def test_resumable_and_idempotent(self):
        stub = client.parse_schedule_week(fx("schedule_week.json"))
        box = client.parse_boxscore(fx("boxscore.json"))
        one = dict(stub["games"][0], id=2026020373, state="OFF", game_type=2, date="2026-11-22")
        week = {"games": [one, dict(one, id=2026020374, state="FUT")], "next": None}
        fd, path = tempfile.mkstemp(suffix=".sqlite")
        os.close(fd)
        url = "sqlite:///" + path.replace("\\", "/")
        try:
            with mock.patch.object(client, "schedule_week", return_value=week), \
                    mock.patch.object(client, "boxscore", return_value=box) as bx, \
                    mock.patch.object(client, "skater_names", return_value=[]), \
                    mock.patch.object(client, "goalie_names", return_value=[]), \
                    mock.patch.object(client, "player_landing", return_value=None):
                r1 = backfill.run(since="2026-11-22", until="2026-11-22", db=url)
                self.assertEqual((r1["stored"], r1["skipped_not_final"]), (1, 1))
                r2 = backfill.run(since="2026-11-22", until="2026-11-22", db=url)
                self.assertEqual((r2["stored"], r2["skipped_done"]), (0, 1))
                self.assertEqual(bx.call_count, 1)            # never fetched twice
            self.assertEqual(store.counts()["player_games"], 10)
        finally:
            store.init("sqlite://")
            try:
                os.remove(path)
            except OSError:
                pass


class StateMath(unittest.TestCase):
    def test_decay_and_shrink(self):
        self.assertEqual(stats.decay(None), 1.0)
        self.assertAlmostEqual(stats.decay(5) ** 5, 0.5)
        self.assertAlmostEqual(model._shrink(10.0, 100.0, 0.05, 100.0), (10 + 5) / 200)
        self.assertEqual(model._regress(1.3, 10, None), 1.0)
        self.assertAlmostEqual(model._regress(1.3, 10, 10), 1.15)

    def test_replay_walk_forward(self):
        games, sk, gk, _ = synth_league(n_days=26)
        seen = []

        def hook(st, day, todays):
            # nothing dated `day` is in the State yet
            seen.append((day, st.last_date))
        st = stats.replay(games, sk, gk, stats.Grid(toi=(6,), rate=(40,), team=(40,), sv=(None,)), hook)
        self.assertTrue(all(last is None or last < day for day, last in seen))
        self.assertEqual(st.games, len(games))
        p = st.skaters[8000000]
        self.assertEqual(len(p.log), 26)
        self.assertEqual(st.missed(p), 0)
        # EW mean of TOI equals the hand-computed weighted mean
        d = stats.decay(6)
        tois = [x["toi"] for x in p.log]
        w = [d ** (len(tois) - 1 - i) for i in range(len(tois))]
        self.assertAlmostEqual(p.toi_ew[0][0] / p.toi_ew[0][1], sum(a * b for a, b in zip(w, tois)) / sum(w))
        # the arena that inflates hits gets a factor above 1, the others below
        vf = st.venue_factors()
        self.assertGreater(vf["AAA"]["hits"], 1.0)
        self.assertTrue(all(vf[t]["hits"] < 1.0 for t in ("BBB", "CCC", "DDD")))
        # season average, and last season's as the opening-night fallback
        self.assertAlmostEqual(st.season_avg(8000000, "sog", 20252026), sum(x["sog"] for x in p.log) / 26)
        self.assertAlmostEqual(st.season_avg(8000000, "sog", 20262027), sum(x["sog"] for x in p.log) / 26)
        self.assertIsNone(st.season_avg(123, "sog", 20252026))

    def test_season_boundary_discount(self):
        games, sk, gk, _ = synth_league(n_days=12)
        # move the last two days into a new season
        late = {g["date"] for g in games[-4:]}
        for x in games + sk + gk:
            if x.get("date") in late:
                x["season"] = 20262027
        g = stats.Grid(toi=(6,), rate=(None,), team=(40,), sv=(None,), season=(1.0, 0.5))
        st = stats.replay(games, sk, gk, g)
        p = st.skaters[8000000]
        old = [x for x in p.log if x["season"] == 20252026]
        new = [x for x in p.log if x["season"] == 20262027]
        full, half = p.rate[0], p.rate[1]                     # flat index: discount * len(rate) + half-life
        self.assertAlmostEqual(full[0], sum(x["toi"] for x in p.log))
        self.assertAlmostEqual(half[0], 0.5 * sum(x["toi"] for x in old) + sum(x["toi"] for x in new))
        self.assertAlmostEqual(half[1], 0.5 * sum(x["sog"] for x in old) + sum(x["sog"] for x in new))
        P = {"season_disc": 0.5, "shots": {"rate_hl": None}}
        self.assertEqual(stats.skater_index(g, P)["sog"], 1)

    def test_role_bands(self):
        self.assertEqual(stats.role_band("F", 11.0), 0)
        self.assertEqual(stats.role_band("F", 17.0), 3)
        self.assertEqual(stats.role_band("D", 25.0), 5)
        self.assertEqual(stats.role_band("F", None), 0)
        games, sk, gk, _ = synth_league(n_days=26)
        with mock.patch.object(stats, "ROLE_MIN_TOI", 100.0):
            st = stats.replay(games, sk, gk, stats.Grid())
            top = st.skater_raw(8000000, opp="BBB", home=1)      # ~17 min, the most shots
            low = st.skater_raw(8000003, opp="BBB", home=1)      # ~14 min
            self.assertGreater(top["role_band"], low["role_band"])
            self.assertGreater(top["prr_sog"], low["prr_sog"])   # players in a bigger role shoot more
            self.assertNotAlmostEqual(top["prr_sog"], top["pr_sog"])
            # a game counts toward the role pools only after the player's third
            self.assertLess(sum(b["toi"] for b in st.role["F"]), st.pos["F"]["toi"])
        # below the minutes floor a band falls back to the position's rate
        st2 = stats.replay(games, sk, gk, stats.Grid())
        self.assertAlmostEqual(st2.role_rate("F", 5, "sog"), st2.pos_rate("F", "sog"))

    def test_opponent_allowance_direction(self):
        games, sk, gk, _ = synth_league(n_days=26)
        # make DDD concede far more shots: double every opponent shot against it
        for r in sk:
            if r["opponent"] == "DDD":
                r["sog"] *= 2
        st = stats.replay(games, sk, gk, stats.Grid())
        f_d = st.skater_features(8000000, opp="DDD", home=1, P=model.PARAMS)
        f_b = st.skater_features(8000000, opp="BBB", home=1, P=model.PARAMS)
        self.assertGreater(f_d["opp_sog"] / f_d["lg_sog"], 1.2)
        self.assertGreater(model.skater_means(f_d)["sog"], model.skater_means(f_b)["sog"])

    def test_features_flatten_same_for_arrays(self):
        games, sk, gk, _ = synth_league(n_days=20)
        st = stats.replay(games, sk, gk, stats.Grid(toi=(4, 6), rate=(20, 40), team=(40,), sv=(None,)))
        P = json.loads(json.dumps(model.PARAMS))
        P["toi_hl"], P["shots"]["rate_hl"] = 4, 20
        raw = st.skater_raw(8000001, opp="BBB", home=0)
        f = stats.flatten_skater(raw, stats.skater_index(st.grid, P))
        self.assertAlmostEqual(f["toi_ew"], raw["toi_ew"][0])
        self.assertAlmostEqual(f["t_sog"], raw["rate"][0][0])
        # the same selection over array columns gives the same numbers
        cols = backtest._Raw("skater")
        cols.add(raw)
        cols.add(raw)
        fa = stats.flatten_skater(cols.arrays(), stats.skater_index(st.grid, P))
        mm, ma = model.skater_means(f, P), model.skater_means(fa, P)
        for k in ("toi", "sog", "goals", "assists", "points", "hits", "blocks"):
            self.assertAlmostEqual(float(mm[k]), float(ma[k][0]), places=12)


class Distributions(unittest.TestCase):
    def test_nb_vec_sums_to_one(self):
        for mu, d in ((0.2, 1.0), (2.3, 1.2), (28.0, 1.6), (0.01, 2.0)):
            v = model.nb_vec(mu, d)
            self.assertAlmostEqual(sum(v), 1.0, places=9)
            self.assertAlmostEqual(model.summarize(v)["mean"], mu, delta=1e-6 + 1e-6 * mu)

    def test_mid_p_median_agrees_with_the_settled_side(self):
        rng = random.Random(3)
        for _ in range(400):
            mu, d = rng.uniform(0.05, 30.0), rng.uniform(1.0, 3.0)
            pmf = model.nb_vec(mu, d)
            med = model.summarize(pmf)["median"]
            for k in range(0, int(mu * 2) + 3):
                for line in (k + 0.5, float(k)):
                    lp = model.line_probs(pmf, line)
                    if abs(lp["p_over"] - lp["p_under"]) < 1e-9 or abs(med - line) < 1e-9:
                        continue
                    self.assertEqual(med > line, lp["p_over"] > lp["p_under"], (mu, d, line, med, lp))

    def test_goals_median_is_informative(self):
        # a plain median says 0 for nearly every skater's goals; the fair line does not
        lo, hi = model.summarize(model.nb_vec(0.1, 1.0))["median"], model.summarize(model.nb_vec(0.6, 1.0))["median"]
        self.assertTrue(0 < lo < hi < 0.5)

    def test_whole_line_push(self):
        pmf = model.nb_vec(2.0, 1.0)
        lp = model.line_probs(pmf, 2.0)
        self.assertAlmostEqual(lp["push"], math.exp(-2) * 2, places=9)
        self.assertAlmostEqual(lp["p_over"] + lp["p_under"], 1.0)
        self.assertAlmostEqual(lp["over"] + lp["under"] + lp["push"], 1.0)

    def test_saves_mixture(self):
        full = model.saves_vec(28.0, 0.9, 1.5, {"p": 0.0, "phi_full": 1.0, "phi_pull": 0.5, "sv_pull": 0.8})
        mixed = model.saves_vec(28.0, 0.9, 1.5, {"p": 0.08, "phi_full": 1.0, "phi_pull": 0.5, "sv_pull": 0.8})
        self.assertAlmostEqual(sum(mixed), 1.0, places=9)
        self.assertAlmostEqual(model.summarize(full)["mean"], 25.2, places=4)
        self.assertLess(model.summarize(mixed)["median"], model.summarize(full)["median"])
        self.assertAlmostEqual(model.saves_mean(28.0, 0.9, {"p": 0.08, "phi_full": 1.0, "phi_pull": 0.5, "sv_pull": 0.8}),
                               0.92 * 25.2 + 0.08 * 14 * 0.8)

    def test_calibration_monotone_symmetric(self):
        self.assertAlmostEqual(model.calibrated(0.5, 0.4), 0.5)
        self.assertLess(model.calibrated(0.7, 0.5), 0.7)
        self.assertLess(model.calibrated(0.6, 0.5), model.calibrated(0.7, 0.5))
        self.assertAlmostEqual(model.calibrated(0.3, 0.5), 1 - model.calibrated(0.7, 0.5))

    def test_points_dispersion(self):
        f = {"pts_mean": 1.0, "pts_var": 2.0, "pts_n": 30}
        self.assertAlmostEqual(float(model.points_dispersion(f, 1.2, 30.0)), 0.5 * 2.0 + 0.5 * 1.2)
        self.assertAlmostEqual(float(model.points_dispersion(f, 1.2, None)), 1.2)
        self.assertEqual(float(model.points_dispersion({"pts_mean": 0.5, "pts_var": 0.1, "pts_n": 30}, 1.0, 1.0)), 1.0)


class ModelInterface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        load_synth(n_days=26)

    def test_project_shape_and_coherence(self):
        r = model.project("Player Alpha0", "shots", 2.5, team="AAA", opponent="BBB", home=True,
                          start="2025-10-27T23:00:00Z")
        for k in ("sport", "player", "player_id", "team", "opponent", "market", "line", "projection",
                  "projection_mean", "p_over", "p_under", "p_push", "lean", "edge", "confidence",
                  "model_version", "drivers", "games"):
            self.assertIn(k, r)
        self.assertEqual((r["sport"], r["market"], r["team"], r["opponent"]), ("nhl", "shots", "AAA", "BBB"))
        self.assertEqual(r["model_version"], model.MODEL_VERSION)
        self.assertAlmostEqual(r["p_over"] + r["p_under"], 1.0, places=3)
        self.assertEqual(r["lean"], "OVER" if r["projection"] > 2.5 else "UNDER")
        self.assertAlmostEqual(r["edge"], round(r["projection"] - 2.5, 2), places=2)
        self.assertIsInstance(r["confidence"], int)
        self.assertGreaterEqual(r["confidence"], 50)
        self.assertLessEqual(len(r["games"]), 20)
        self.assertGreaterEqual(r["games"][0]["date"], r["games"][-1]["date"])
        self.assertIn("toi_projected", r["drivers"])

    def test_points_are_goals_plus_assists(self):
        kw = dict(team="AAA", opponent="CCC", home=False)
        g = model.project("Player Alpha1", "goals", None, **kw)
        a = model.project("Player Alpha1", "hockey_assists", None, **kw)
        p = model.project("Player Alpha1", "hockey_points", None, **kw)
        self.assertAlmostEqual(p["drivers"]["goals_mean"] + p["drivers"]["assists_mean"], p["projection_mean"], places=2)
        self.assertAlmostEqual(g["projection_mean"] + a["projection_mean"], p["projection_mean"], places=2)
        self.assertNotIn("p_over", p)                         # line=None: no line probabilities

    def test_saves_and_other_markets(self):
        r = model.project("Goalie Alpha8", "saves", 21.5, team="AAA", opponent="BBB", home=True)
        self.assertEqual(r["market"], "saves")
        self.assertTrue(r["drivers"]["starter_assumed"])
        for m in ("hits", "blocked_shots", "hockey_assists"):
            self.assertTrue(model.project("Player Alpha4", m, 0.5, team="AAA", opponent="DDD", home=True))

    def test_never_raises(self):
        self.assertEqual(model.project("Nobody Atall", "shots", 2.5), {})
        self.assertEqual(model.project("Player Alpha0", "aces", 2.5), {})
        self.assertEqual(model.project(None, "shots", 2.5), {})
        self.assertEqual(model.project("Player Alpha0", "saves", 2.5), {})   # a skater has no saves
        with mock.patch.object(model, "market_pmf", side_effect=RuntimeError("boom")):
            self.assertEqual(model.project("Player Alpha0", "shots", 2.5), {})

    def test_team_names_resolve(self):
        idx = model._index()
        self.assertEqual(model.team_abbrev("AAA", idx), "AAA")
        self.assertEqual(model.team_abbrev("Alphaville Alphas", idx), "AAA")
        self.assertEqual(model.team_abbrev("alphas", idx), "AAA")
        self.assertIsNone(model.team_abbrev("Nowhere FC", idx))
        self.assertEqual(model.TEAM_ALIASES["LA"], "LAK")

    def test_price_board(self):
        from src.books.schema import player_key
        rows = [{"player": "Player Alpha0", "player_key": player_key("Player Alpha0"), "market": "shots", "line": 2.5,
                 "team": "AAA", "opponent": "BBB", "home": "Alphaville Alphas", "away": "Bravoville Bravos",
                 "start": "2025-10-27T23:00:00Z"},
                {"player": "Player Bravo2", "player_key": player_key("Player Bravo2"), "market": "hits", "line": 1.5,
                 "team": None, "opponent": None, "home": "AAA", "away": "BBB", "start": "2025-10-27T23:00:00Z"},
                {"player": "Nobody", "player_key": "nobody", "market": "shots", "line": 2.5},
                {"player": "Player Alpha0", "player_key": "player alpha0", "market": "aces", "line": 2.5}]
        out = model.price_board(rows)
        self.assertEqual(set(out), {("player alpha0", "shots"), ("player bravo2", "hits")})
        o = out[("player alpha0", "shots")]
        for k in ("projection", "line", "lean", "confidence", "edge", "p_over", "model_version", "opponent", "team",
                  "prop", "tipoff", "book"):
            self.assertIn(k, o)
        self.assertEqual((o["prop"], o["book"], o["opponent"]), ("Shots on Goal", None, "BBB"))
        b = out[("player bravo2", "hits")]
        self.assertEqual((b["team"], b["opponent"]), ("BBB", "AAA"))     # team from his log, opponent from home/away
        self.assertEqual(model.price_board(None), {})

    def test_search_and_log(self):
        hits = model.search("alpha")
        self.assertTrue(hits and all({"name", "team", "id"} <= set(h) for h in hits))
        self.assertEqual(model.search(""), [])
        lg = model.player_log("Player Alpha0", n=5)
        self.assertEqual(len(lg), 5)
        self.assertGreater(lg[0]["date"], lg[-1]["date"])
        self.assertIn("shots", lg[0])
        gl = model.player_log("Goalie Alpha8", n=3)
        self.assertIn("saves", gl[0])
        self.assertEqual(model.player_log("Nobody"), [])

    def test_as_of_excludes_the_game_date(self):
        st = stats.state(as_of="2025-10-10", grid=model._grid())
        self.assertTrue(st.last_date < "2025-10-10")


class BacktestHelpers(unittest.TestCase):
    def test_proxy_line_and_l10(self):
        l10 = np.array([[0, 1, 2, 3, 4, 0, 1, 2, 3, 4], [0] * 10, [1] * 5 + [0] * 5], dtype=float)
        L = backtest.proxy_line(l10)
        self.assertEqual(list(L), [2.5, 0.5, 0.5])
        o, u = backtest.l10_counts(l10, L)
        self.assertEqual(list(o), [4, 0, 5])
        self.assertEqual(list(u), [6, 10, 5])                 # row 3 is a tie: no lean

    def test_nb_logpmf_matches_core(self):
        from core.odds import nb_pmf
        y = np.array([0, 1, 3, 7, 12])
        for mu, d in ((2.0, 1.3), (0.4, 1.05), (25.0, 1.8)):
            got = np.exp(backtest.nb_logpmf(y, mu, d))
            want = [nb_pmf(int(k), mu, d) for k in y]
            for a, b in zip(got, want):
                self.assertAlmostEqual(a, b, places=10)

    def test_fit_k_recovers_slope(self):
        rng = np.random.default_rng(1)
        p_raw = rng.uniform(0.2, 0.8, 40000)
        p_true = 1 / (1 + np.exp(-0.6 * np.log(p_raw / (1 - p_raw))))
        y = (rng.uniform(size=p_raw.size) < p_true).astype(float)
        self.assertAlmostEqual(backtest.fit_k(p_raw, y), 0.6, delta=0.06)
        a, b = backtest.logit_slope(p_true, y)
        self.assertAlmostEqual(b, 1.0, delta=0.1)
        self.assertAlmostEqual(a, 0.0, delta=0.05)

    def test_deviance_and_golden(self):
        self.assertAlmostEqual(backtest.deviance([0, 1, 2], [0.0001 + 0, 1, 2]), 2 * 0.0001 / 3, places=6)
        x, _ = backtest.golden(lambda v: -(v - 1.7) ** 2, 1.0, 4.0)
        self.assertAlmostEqual(x, 1.7, places=5)


if __name__ == "__main__":
    unittest.main()
