"""Decompose v2's projection into team volume x share x efficiency on every
2026 team-game (weeks 2+), walk-forward (every input cut before the week), and
compare each factor with what happened and with the player's recent per-game
volume. Writes decompose_<season>.csv beside this file and prints summaries.

Active sets compared:
  replay  who actually took a snap that week (the acceptance replay's rule)
  prodA   production's rule with no injury report: last two games + the player
  prodB   production's rule with a perfect OUT list: last two games minus
          everyone who did not play that week, plus the player

usage: python decompose.py [season] [first_week] [last_week]
"""
import os
import sys

import _env
from nfl import model2 as m2

SEASON = int(sys.argv[1]) if len(sys.argv) > 1 else 2026
W0 = int(sys.argv[2]) if len(sys.argv) > 2 else 2
W1 = int(sys.argv[3]) if len(sys.argv) > 3 else 18


def main():
    import pandas as pd
    cur = m2.prep(SEASON)
    m2.prep(SEASON - 1)
    out = []
    weeks = sorted({w for t in cur["teams"].values() for w in t})
    for week in weeks:
        if week < W0 or week > W1:
            continue
        for team, tw in cur["teams"].items():
            g = tw.get(week)
            if not g:
                continue
            tv = m2.team_volume(team, SEASON, week, g["spread"], g["total"])
            played = cur["played"].get((team, week), set())
            union = m2.active_set(team, SEASON, week, set())
            sets = {"replay": set(played), "prodA": set(union),
                    "prodB": set(union) & set(played),
                    "prodR": _env.prod_report_active(team, SEASON, week)}
            proj = {}
            for nm, s in sets.items():
                proj[nm] = m2.project_team(team, SEASON, week, active=s, opponent=g["opp"],
                                           spread=g["spread"], total=g["total"], shares=False)
            qs = _env.report_q(team, SEASON, week)
            # fix1R: participation weights only; fixR / fixA: the full NFL_V2_FIX
            for nm, base, sh in (("fix1R", "prodR", False), ("fixR", "prodR", True),
                                 ("fixA", "prodA", True)):
                s = sets[base]
                av = m2.participation(team, SEASON, week, s, set() if nm == "fixA" else qs)
                proj[nm] = m2.project_team(team, SEASON, week, active=s, opponent=g["opp"],
                                           spread=g["spread"], total=g["total"], avail=av,
                                           shares=sh)
            sets["fix1R"] = sets["fixR"] = sets["prodR"]
            sets["fixA"] = sets["prodA"]
            keys = set(proj["replay"]) | set(proj["prodA"])
            for k in keys:
                a = cur["pg"].get((team, week, k))
                hist = m2._history(k, SEASON, week)
                h4 = hist[:4]
                row = {"season": SEASON, "week": week, "team": team, "key": k,
                       "played": a is not None,
                       "in_union": k in union, "in_played": k in played,
                       "tv_targets": tv["targets"], "tv_carries": tv["carries"],
                       "tv_dropbacks": tv["dropbacks"], "tv_plays": tv["plays"],
                       "tv_pass_rate": tv["pass_rate"], "tv_tpd": tv["tpd"],
                       "team_targets": g["targets"], "team_carries": g["carries"],
                       "team_dropbacks": g["dropbacks"], "team_plays": g["plays"],
                       "spread": g["spread"], "total": g["total"],
                       "trail_tgt": sum(h["tgt"] for h in h4) / max(1, len(h4)),
                       "trail_car": sum(h["car"] for h in h4) / max(1, len(h4)),
                       "trail_ts": sum(h["ts"] for h in h4) / max(1, len(h4)),
                       "trail_cs": sum(h["cs"] for h in h4) / max(1, len(h4)),
                       "trail_rec": sum(h["rec"] for h in h4) / max(1, len(h4)),
                       "trail_rec_yds": sum(h["rec_yds"] for h in h4) / max(1, len(h4)),
                       "trail_rush_yds": sum(h["rush_yds"] for h in h4) / max(1, len(h4)),
                       "n_hist": len(hist),
                       "n_cur": sum(1 for h in hist if h["season"] == SEASON)}
                if a is not None:
                    row.update({"tgt": a["tgt"], "car": a["car"], "rec": a["rec"],
                                "rec_yds": a["rec_yds"], "rush_yds": a["rush_yds"],
                                "att": a["att"], "pass_yds": a["pass_yds"],
                                "ts_act": a["ts"], "cs_act": a["cs"], "snap": a.get("snap")})
                for nm in sets:
                    r = proj[nm].get(k)
                    if not r:
                        continue
                    row["pos"] = r["position"]
                    for f in ("ts", "cs", "ds", "cr", "ypt", "ypc", "targets", "carries"):
                        row[f"{nm}_{f}"] = r.get(f)
                    row[f"{nm}_norm_ts"] = r["norm"]["ts"]
                    row[f"{nm}_norm_cs"] = r["norm"]["cs"]
                    for p, v in r["mu"].items():
                        row[f"{nm}_mu_{p}"] = v
                    row[f"{nm}_of_ypa"] = r["opp_factor"]["ypa"]
                    row[f"{nm}_of_cmp"] = r["opp_factor"]["cmp"]
                    row[f"{nm}_of_ypc"] = r["opp_factor"]["ypc"]
                out.append(row)
        print(f"{SEASON} week {week}: {len(out)} rows", flush=True)
    df = pd.DataFrame(out)
    df.to_csv(os.path.join(_env.HERE, f"decompose_{SEASON}.csv"), index=False)
    print("wrote", len(df))


if __name__ == "__main__":
    main()
