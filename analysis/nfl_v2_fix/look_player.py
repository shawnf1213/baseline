"""Print a player's share history and the weights model2 gives each game.
usage: python look_player.py "Tucker Kraft" GB 8 [ts|cs|ds]"""
import sys

import _env
from nfl import model2 as m2
from nfl.usage import _norm_player

name, team, week = sys.argv[1], sys.argv[2], int(sys.argv[3])
metric = sys.argv[4] if len(sys.argv) > 4 else "ts"
season = 2026
key = _norm_player(name)
cur, pri = m2.prep(season), m2.prep(season - 1)
played = {season: cur["played"], season - 1: pri["played"]}
hist = m2._history(key, season, week)
union = m2.active_set(team, season, week, set())
actual = cur["played"].get((team, week), set())
keys = m2._key_teammates(team, season, week, metric)
print("key teammates", metric, keys)
print("in union(last2):", [k for k in keys], [k in union for k in keys])
print("played this week:", [k in actual for k in keys])
for label, act in (("union", union | {key}), ("actual", actual | {key})):
    ks = [(x, x in act) for x in keys if x != key]
    snaps = sorted(g["snap"] for g in hist if g.get("snap"))
    med = snaps[len(snaps) // 2] if snaps else None
    num = den = 0.0
    print(f"--- {label} active set; median snap {med}")
    for age, g in enumerate(hist):
        w0 = 0.5 ** (age / m2.HL_SHARE) * (1.0 if g["season"] == season else m2.RHO_SHARE)
        cw = m2._ctx_weight(g, team, ks, played)
        pw = m2.PARTIAL_W if (med and g.get("snap") is not None and g["snap"] < 0.5 * med) else 1.0
        w = w0 * cw * pw
        num += w * g[metric]
        den += w
        if age < 16:
            tg = (cur if g["season"] == season else pri)["teams"].get(g["team"], {}).get(g["week"], {})
            print(f"  {g['season']} w{g['week']:2} {g['team']:3} tgt {g['tgt']:4.0f}/{tg.get('targets', 0):3.0f} "
                  f"car {g['car']:4.0f}/{tg.get('carries', 0):3.0f} share {g[metric]:.3f} snap {g.get('snap')} "
                  f"rec {g['rec']:3.0f} yds {g['rec_yds']:4.0f} w0 {w0:.3f} ctx {cw:.3f} part {pw:.2f} -> {w:.3f}")
    print(f"  raw share {num/den:.4f} (den {den:.2f})")
