"""The v3 tag routes model2's fix by VERSION (2026-11-03 integration).

On tonight's pending lines (the agent's priced_pending.json + injuries_now.json):
  - props.project(version=None)               -> live = v3, fix on
  - props.project(version="2026.10.26-nfl-v2") -> v2, fix off, and equal to
    model2.project with the env switches off (production v2, verify_fix_off.py)
  - props.project(version="2026.10.25-nfl-v1") -> v1, model2 untouched
Prints counts and every mismatch. Read-only.
"""
import json
import os

import _env
from nfl import model2 as m2, props, versions as ver

SEASON = 2026


def main():
    assert ver.LIVE_VERSION == "2026.11.03-nfl-v3", ver.LIVE_VERSION
    assert ver.applies("v2_fix") and ver.applies("v2")
    assert not ver.applies("v2_fix", "2026.10.26-nfl-v2")
    assert not ver.applies("v2", "2026.10.25-nfl-v1")
    rows = json.load(open(os.path.join(_env.PROD_DIR, "priced_pending.json"),
                          encoding="utf-8"))["rows"]
    inj = json.load(open(os.path.join(_env.HERE, "injuries_now.json"), encoding="utf-8"))
    m2.injuries = lambda: inj           # the same report for every arm
    sched = _env.games_rows(SEASON)
    seen, n, bad, moved = set(), 0, [], 0
    for r in rows:
        k = (r["player"], r["prop_type"])
        if k in seen:
            continue
        seen.add(k)
        wk = int(r["week"])
        g = sched.get((wk, r["team"]), {})
        game = {"player_team": r["team"], "opponent_team": g.get("opp"),
                "player_spread": g.get("spread"), "total": g.get("total"), "week": wk}
        m2._TEAM_CACHE.clear()
        live = props.project(r["player"], r["prop_type"], line=r["line"], game=game, season=SEASON)
        m2._TEAM_CACHE.clear()
        as_v2 = props.project(r["player"], r["prop_type"], line=r["line"], game=game,
                              season=SEASON, version="2026.10.26-nfl-v2")
        # production v2: the env switches off
        m2.FIX = m2.FIX_SHARES = False
        m2._TEAM_CACHE.clear()
        prod = m2.project(r["player"], r["prop_type"], line=r["line"], game=game, season=SEASON)
        m2.FIX = m2.FIX_SHARES = True
        if not (live and as_v2 and prod) or live.get("skipped"):
            continue
        n += 1
        if (live.get("availability") or {}).get("fix") is not True:
            bad.append((k, "live not fixed"))
        if (as_v2.get("availability") or {}).get("fix") is not False:
            bad.append((k, "v2 fixed"))
        if abs(as_v2["projection_mean"] - prod["projection_mean"]) > 1e-9 or \
                abs((as_v2.get("p_over") or 0) - (prod.get("p_over") or 0)) > 1e-12:
            bad.append((k, f"v2 {as_v2['projection_mean']} != prod {prod['projection_mean']}"))
        if abs(live["projection_mean"] - as_v2["projection_mean"]) > 1e-6:
            moved += 1
    print(f"{n} lines: live=v3 differs from v2 on {moved}; mismatches: {len(bad)}")
    for b in bad[:20]:
        print("  ", b)
    m2._TEAM_CACHE.clear()
    v1 = props.project(rows[0]["player"], rows[0]["prop_type"], line=rows[0]["line"],
                       game={"player_team": rows[0]["team"]}, season=SEASON,
                       version="2026.10.25-nfl-v1")
    print("v1 stamp:", (v1 or {}).get("model_version"))


if __name__ == "__main__":
    main()
