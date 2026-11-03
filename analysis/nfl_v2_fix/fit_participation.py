"""How often does a man in production's rotation actually play?

Production's active set for (team, week) is: everyone who played one of the
team's last two games, minus the report's OUT list, plus anyone LISTED on the
report (questionable / no game status) with history. For every skill player
(WR/TE/RB/QB, 2+ games of history) in that set, record whether he took an
offensive snap that week, by:

  cat   A = played the team's last game, B = missed it but played the one
        before, C = in neither, added because the report lists him
  q     listed QUESTIONABLE that week (vs not listed / listed without status)
  snap  his median offensive snap share over his last four games:
        low < 0.25 <= mid < 0.60 <= high

usage: python fit_participation.py 2024 [2025 ...]   (prints the table)
"""
import collections
import sys

import _env
from nfl import model2 as m2
from nfl import client
from nfl.usage import _norm_player

SKILL = ("WR", "TE", "RB", "QB")


def q_keys(season):
    inj = client.load("injuries", season)
    out = {}
    if len(inj):
        for r in inj.itertuples(index=False):
            if r.report_status == "Questionable":
                out.setdefault((client.normalize_team(r.team), int(r.week)), set()).add(
                    _norm_player(r.full_name))
    return out


def snap_tier(hist):
    s = sorted(g["snap"] for g in hist[:4] if g.get("snap") is not None)
    if not s:
        return "low"
    m = s[len(s) // 2]
    return "low" if m < 0.25 else "mid" if m < 0.60 else "high"


def main(seasons):
    cnt = collections.defaultdict(lambda: [0, 0])
    for season in seasons:
        cur = m2.prep(season)
        m2.prep(season - 1)
        qk = q_keys(season)
        rep = _env.report(season)
        for team, tw in cur["teams"].items():
            wks = sorted(tw)
            for i, week in enumerate(wks):
                if i < 2:
                    continue
                last, prev = wks[i - 1], wks[i - 2]
                p_last = cur["played"].get((team, last), set())
                p_prev = cur["played"].get((team, prev), set())
                actual = cur["played"].get((team, week), set())
                r = rep.get((team, week), {})
                outs = {k for k, s in r.items() if s == "OUT"}
                listed = {k for k, s in r.items() if s in ("LISTED", "Q")}
                cands = ((p_last | p_prev) - outs) | listed
                # ENTRANTS: men who played this week, have the history to be
                # modelled, and were NOT in the rotation production saw — the
                # share the replay gives them and production cannot.
                ent_ts = ent_cs = 0.0
                for k in actual - cands:
                    if len(m2._history(k, season, week)) < m2.MIN_GAMES:
                        continue
                    g = cur["pg"].get((team, week, k))
                    if g is None:
                        continue
                    pos = m2._pos(cur["pos"].get(k))
                    if pos in ("WR", "TE", "RB"):
                        ent_ts += g["ts"]
                    if pos == "RB":
                        ent_cs += g["cs"]
                ENT.append((ent_ts, ent_cs))
                for k in cands:
                    pos = m2._pos(cur["pos"].get(k))
                    if pos not in SKILL:
                        continue
                    hist = m2._history(k, season, week)
                    if len(hist) < m2.MIN_GAMES:
                        continue
                    cat = "A" if k in p_last else "B" if k in p_prev else "C"
                    q = k in qk.get((team, week), set())
                    c = cnt[(cat, q, snap_tier(hist))]
                    c[0] += k in actual
                    c[1] += 1
                    # SHARE-WEIGHTED: the normalisation needs the expected
                    # share MASS that turns up, and bigger roles play more
                    # reliably than the unweighted frequency says.
                    h4 = hist[:4]
                    w_t = sum(h["ts"] for h in h4) / len(h4)
                    w_c = sum(h["cs"] for h in h4) / len(h4)
                    cw = CW[(cat, q, snap_tier(hist))]
                    cw[0] += w_t * (k in actual)
                    cw[1] += w_t
                    cw[2] += w_c * (k in actual)
                    cw[3] += w_c
    print(f"seasons {seasons}: P(plays) in production's rotation")
    for key in sorted(cnt):
        a, n = cnt[key]
        print(f"  cat {key[0]} questionable {str(key[1]):5} snap {key[2]:4}  {a:5}/{n:5} = {a / n:.3f}")
    print("share-weighted P(plays): by target share | by carry share")
    for key in sorted(CW):
        a, n, b, m = CW[key]
        print(f"  cat {key[0]} q {str(key[1]):5} snap {key[2]:4}  tgt-weighted {a / n if n else float('nan'):.3f}"
              f"  car-weighted {b / m if m else float('nan'):.3f}")
    print("share-weighted, pooled over snap tiers (for thin cells): cat q -> tgt / car")
    for cat in "ABC":
        for q in (False, True):
            ks = [k for k in CW if k[0] == cat and k[1] == q]
            a = sum(CW[k][0] for k in ks); n = sum(CW[k][1] for k in ks)
            b = sum(CW[k][2] for k in ks); m = sum(CW[k][3] for k in ks)
            nn = sum(cnt[k][1] for k in ks)
            print(f"  cat {cat} q {str(q):5} n {nn:5}  tgt {a / n if n else float('nan'):.3f}  car {b / m if m else float('nan'):.3f}")
    print("share-weighted by tier, pooled over q=False only, with n:")
    for key in sorted(CW):
        a, n, b, m = CW[key]
        print(f"  {key} n {cnt[key][1]:5} tgt {a / n if n else float('nan'):.3f} car {b / m if m else float('nan'):.3f}")
    for cat in "ABC":
        a = sum(v[0] for k, v in cnt.items() if k[0] == cat)
        n = sum(v[1] for k, v in cnt.items() if k[0] == cat)
        print(f"  cat {cat} all: {a}/{n} = {a / max(1, n):.3f}")
    if ENT:
        ts = [e[0] for e in ENT]
        cs = [e[1] for e in ENT]
        print(f"  entrants' share per team-game (n {len(ENT)}): targets mean {sum(ts)/len(ts):.4f} "
              f"(any {sum(1 for x in ts if x > 0)/len(ts):.3f}); team carries mean "
              f"{sum(cs)/len(cs):.4f} (any {sum(1 for x in cs if x > 0)/len(cs):.3f})")


ENT = []
CW = collections.defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])


if __name__ == "__main__":
    main([int(x) for x in sys.argv[1:]] or [2024])
