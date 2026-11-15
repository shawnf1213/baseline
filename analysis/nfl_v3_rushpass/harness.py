"""Walk-forward replay of the LIVE NFL model (2026.11.03-nfl-v3) with every
component kept, for the rushing / passing yards diagnosis (2026-11-15).

v3 as production runs it (analysis/nfl_v2_fix "fixR"): rotation = who played in
the team's last two games minus the reconstructed report's OUT list plus its
listed players (and the priced player), each man weighted by his chance of
playing (model2.participation), shares on the 10-game half-life. Every input is
cut before the week priced (model2's own cuts; defence ratings through week-1).

One row per played player-game and prop (QB: pass_yards + rush_yards; RB/WR/TE:
receptions, receiving_yards, rush_yards) whose projected OR trailing-four volume
clears the prop's floor. Each row keeps the projection's parts (team volume,
shares, rates, the opponent factors), the player's OBSERVED rates and their
effective counts (so a different shrinkage can be applied offline), the proxy
line, and what actually happened.

usage: py harness.py 2026 [first_week last_week [v3|v4]]   -> <OUT>/h3_<season>.csv
       (v4: the part-way normalisation, model2.NORM_PARTIAL -> h4_<season>.csv)
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _env  # noqa: E402
from nfl import model2 as m2  # noqa: E402
from nfl import backtest2 as bt  # noqa: E402
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("v3env", os.path.join(_env.V3, "_env.py"))
v3env = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(v3env)

SEASON = int(sys.argv[1]) if len(sys.argv) > 1 else 2026
W0 = int(sys.argv[2]) if len(sys.argv) > 2 else 2
W1 = int(sys.argv[3]) if len(sys.argv) > 3 else 18
ARM = sys.argv[4] if len(sys.argv) > 4 else "v3"
PARTIAL = ARM == "v4"
PROPS = ("receptions", "receiving_yards", "rush_yards", "pass_yards")
ACT = bt.ACT
VOLKEY = bt.VOLKEY
FLOOR = {"receptions": 3.0, "receiving_yards": 3.0, "rush_yards": 6.0, "pass_yards": 15.0}


def _vol(r, prop):
    if prop == "pass_yards":
        return r.get("pass_attempts")
    return r["carries"] if prop == "rush_yards" else r["targets"]


def _obs(hist, season, num, den):
    """(observed recency-weighted rate, effective count) — model2._rate with k=0."""
    return m2._rate(hist, season, num, den, 0.0, 0.0)


def main():
    import pandas as pd
    t0 = time.time()
    cur = m2.prep(SEASON)
    m2.prep(SEASON - 1)
    out = []
    weeks = sorted({w for t in cur["teams"].values() for w in t})
    for week in weeks:
        if week < W0 or week > W1:
            continue
        m2._def_factors(SEASON, week)
        for team, tw in cur["teams"].items():
            g = tw.get(week)
            if not g:
                continue
            kw = dict(opponent=g["opp"], spread=g["spread"], total=g["total"])
            played = cur["played"].get((team, week), set())
            rot = v3env.prod_report_active(team, SEASON, week)
            q = v3env.report_q(team, SEASON, week)
            av = m2.participation(team, SEASON, week, rot, q)
            rows = m2.project_team(team, SEASON, week, active=rot, avail=av, shares=True,
                                   partial=PARTIAL, **kw)
            extra = {}
            for k in played:
                a = cur["pg"].get((team, week, k))
                if a is None:
                    continue
                r = rows.get(k)
                if r is None:
                    if k not in extra:
                        act = set(rot) | {k}
                        av2 = m2.participation(team, SEASON, week, act, q)
                        extra[k] = m2.project_team(team, SEASON, week, active=act, avail=av2,
                                                   shares=True, partial=PARTIAL, **kw).get(k)
                    r = extra[k]
                if not r:
                    continue
                pos = r["position"]
                if pos not in ("QB", "RB", "WR", "TE"):
                    continue
                hist = m2._history(k, SEASON, week)
                obs = {nm: _obs(hist, SEASON, num, den) for nm, num, den in
                       (("ypc", "rush_yds", "car"), ("ypt", "rec_yds", "tgt"), ("cr", "rec", "tgt"),
                        ("cmp", "cmp", "att"), ("ypcmp", "pass_yds", "cmp"), ("sack", "sk", "drop"))}
                tv = r["team_volume"]
                for prop in PROPS:
                    if prop == "pass_yards" and pos != "QB":
                        continue
                    if pos == "QB" and prop not in ("pass_yards", "rush_yards"):
                        continue
                    mu = r["mu"].get(prop)
                    if not isinstance(mu, (int, float)):
                        continue
                    h4 = hist[:4]
                    trail = sum(h[VOLKEY[prop]] for h in h4) / max(1, len(h4))
                    vol = _vol(r, prop)
                    if trail < FLOOR[prop] and (vol or 0) < FLOOR[prop]:
                        continue
                    row = {"season": SEASON, "week": week, "team": team, "opp": g["opp"],
                           "key": k, "name": r["name"], "pos": pos, "prop": prop,
                           "games": r["games"], "games_current": r["games_current"],
                           "actual": a[ACT[prop]], "vol_actual": a[VOLKEY[prop]],
                           "a_tgt": a["tgt"], "a_rec": a["rec"], "a_rec_yds": a["rec_yds"],
                           "a_car": a["car"], "a_rush_yds": a["rush_yds"], "a_att": a["att"],
                           "a_cmp": a["cmp"], "a_pass_yds": a["pass_yds"], "a_sk": a["sk"],
                           "a_snap": a.get("snap"),
                           "proxy_line": bt._proxy_line(hist, ACT[prop]), "trail_vol": trail,
                           "spread": g["spread"], "total": g["total"],
                           "in_rot": k in rot, "p_ts": av["ts"].get(k), "p_cs": av["cs"].get(k),
                           "mu": mu, "vol": vol,
                           "targets": r["targets"], "carries": r["carries"],
                           "dropbacks": r["dropbacks"], "pass_attempts": r.get("pass_attempts"),
                           "ts": r["ts"], "cs": r["cs"], "ds": r["ds"],
                           "norm_ts": r["norm"]["ts"], "norm_cs": r["norm"]["cs"],
                           "norm_ds": r["norm"]["ds"],
                           "trail_car": sum(h["car"] for h in h4) / max(1, len(h4)),
                           "trail_tgt": sum(h["tgt"] for h in h4) / max(1, len(h4)),
                           "trail_att": sum(h["att"] for h in h4) / max(1, len(h4)),
                           "trail_cs": sum(h["cs"] for h in h4) / max(1, len(h4)),
                           "trail_ts": sum(h["ts"] for h in h4) / max(1, len(h4)),
                           "max_cs": max((h["cs"] for h in hist), default=0.0),
                           "cr": r["cr"], "ypt": r["ypt"], "ypc": r["ypc"],
                           "cmp": r.get("cmp"), "ypcmp": r.get("ypcmp"), "sack": r.get("sack"),
                           "of_ypa": r["opp_factor"]["ypa"], "of_cmp": r["opp_factor"]["cmp"],
                           "of_ypc": r["opp_factor"]["ypc"],
                           "tv_drop": tv.get("dropbacks"), "tv_car": tv.get("carries"),
                           "tv_tgt": tv.get("targets"), "tv_plays": tv.get("plays"),
                           "tv_pr": tv.get("pass_rate"), "tv_games": tv.get("games")}
                    for nm, (o, n) in obs.items():
                        row[f"obs_{nm}"] = o
                        row[f"n_{nm}"] = n
                    out.append(row)
        print(f"{SEASON} w{week}: {len(out)} rows ({time.time() - t0:.0f}s)", flush=True)
    df = pd.DataFrame(out)
    path = os.path.join(_env.OUT, f"h{'4' if PARTIAL else '3'}_{SEASON}.csv")
    df.to_csv(path, index=False)
    print("wrote", len(df), path)


if __name__ == "__main__":
    main()
