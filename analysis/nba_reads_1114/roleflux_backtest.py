"""Backtest: score ROLE FLUX as rotation risk in the NBA confidence (operator
2026-11-15, the information gap: the market knows the rotation; we price a
player whose role is about to change as if it were settled).

ROLE FLUX, from what production knows at pricing time:
  promotion  he is a bench player this season (starts / games < 0.3, 3+ games)
             and a teammate who is a usual starter (>= 0.7, 3+ games) is OUT
             tonight on our report;
  demotion   he has been starting (2+ of his last 3 games) without being a
             usual starter (< 0.7), and a usual starter is BACK tonight.
Start shares from the stored starters through the night before; teammate states
from the line's stored teammate term (out / back).

THE CHANGE: such a player's minutes are scored as volatile in the framework
confidence (the existing minutes-stability component: stable +8, variable 0,
volatile -14). Projections, P(side), the calibrated % and edge are unchanged.
The board's bar (board._passes) and order (board._rank_key, one prop per player)
are re-applied to the stored lines with the new framework number.
"""
import collections as C
import json
import os
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.argv = ["gap_info.py"]
HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "gap_info.py"), encoding="utf-8").read().split("# ── A. posted picks")[0]
exec(src)                                    # loads RAW, STARTERS, LOGS, helpers (norm, tm, ...)

LIVE = ("2026.10.31-matchup", "2026.11.03-calibrated")
DAYS = sorted(STARTERS)
PID = dict(zip(LOGS["key"], LOGS["player_id"].astype(str)))
_games_memo = {}


def games_before(pid, day):
    k = (pid, day)
    if k not in _games_memo:
        g = LOGS[(LOGS["player_id"].astype(str) == pid) & (LOGS["d"] < day) & (LOGS["min"] > 0)]
        _games_memo[k] = sorted(g["d"].tolist())
    return _games_memo[k]


def share(key, day):
    pid = PID.get(key)
    if not pid:
        return None, 0
    gd = games_before(pid, day)
    if not gd:
        return None, 0
    s = sum(1 for d in gd if d in STARTERS and pid in STARTERS[d])
    return s / len(gd), len(gd)


def starting_now(key, day):
    pid = PID.get(key)
    gd = games_before(pid, day) if pid else []
    last3 = gd[-3:]
    if len(last3) < 2:
        return False
    return sum(1 for d in last3 if d in STARTERS and pid in STARTERS[d]) >= 2


def flux(r):
    day, me = r["slate_date"], norm(r["player"])
    my, n = share(me, day)
    if my is None or n < 3:
        return None
    mates = (r.get("absence_fit") or {}).get("mates") or []
    st = [(norm(str(m).rsplit(":", 1)[0]), str(m).rsplit(":", 1)[1]) for m in mates if ":" in str(m)]

    def usual_starter(k):
        s, g = share(k, day)
        return s is not None and g >= 3 and s >= 0.7
    if my < 0.3 and any(state == "out" and usual_starter(k) for k, state in st):
        return "promotion"
    if my < 0.7 and starting_now(me, day) and any(state == "back" and usual_starter(k) for k, state in st):
        return "demotion"
    return None


MIN_PROB, MIN_EDGE_SD, MIN_CONF = 0.52, 0.10, 60
COMBO = ("pra", "pr", "pa", "ra")
C_PROB, C_ESD, C_CONF = 0.56, 0.20, 68
STAB = {"stable": 8, "variable": 0, "volatile": -14}


def conf_fw(r):
    v = r.get("confidence_framework")
    if isinstance(v, (int, float)):
        return float(v)
    return float(r.get("confidence") or 0) if r.get("model_version") == "2026.10.31-matchup" else None


def passes(r, conf):
    p, esd = r.get("p_side") or 0.0, r.get("edge_sd") or 0.0
    if r.get("prop") in COMBO:
        return p >= C_PROB and esd >= C_ESD and conf >= C_CONF
    return p >= MIN_PROB and esd >= MIN_EDGE_SD and conf >= MIN_CONF


rows = [r for r in RAW if r.get("model_version") in LIVE and r.get("status") in ("graded", "void")
        and isinstance(r.get("line"), (int, float))]
for r in rows:
    r["_flux"] = flux(r)
    c = conf_fw(r)
    r["_conf0"] = c
    if c is None:
        r["_conf1"] = None
        continue
    pen = (STAB["volatile"] - STAB.get(r.get("rotation") or "", STAB["volatile"])) if r["_flux"] else 0
    r["_conf1"] = c + pen


def wl(rs):
    w = sum(1 for r in rs if r.get("result") == "W")
    l = sum(1 for r in rs if r.get("result") == "L")
    return w, l


def fmt(rs):
    w, l = wl(rs)
    return f"{w}-{l} ({100 * w / (w + l):.1f}%)" if w + l else "0-0"


def board(rs, arm):
    """Per (version, book, slate): qualified rows ranked (conf, edge_sd), one prop per player;
    returns the top-10 list and the top-4 (slip pool)."""
    by = C.defaultdict(list)
    for r in rs:
        c = r[f"_conf{arm}"]
        if c is None or not passes(r, c):
            continue
        by[(r["model_version"], r["book"], r["slate_date"])].append(r)
    top10, top4, qual = [], [], []
    for k, g in by.items():
        g.sort(key=lambda r: (-(r[f"_conf{arm}"]), -(r.get("edge_sd") or 0)))
        seen, keep = set(), []
        for r in g:
            if r["player"] in seen:
                continue
            seen.add(r["player"])
            keep.append(r)
        qual += keep
        top10 += keep[:10]
        top4 += keep[:4]
    return qual, top10, top4


print("# Role flux scored as rotation risk — board re-applied to the stored lines")
fl = [r for r in rows if r["_flux"]]
print(f"lines with role flux: {len(fl)} of {len(rows)} (promotion {sum(1 for r in fl if r['_flux'] == 'promotion')}, "
      f"demotion {sum(1 for r in fl if r['_flux'] == 'demotion')})")
for ver in LIVE + ("BOTH",):
    rs = rows if ver == "BOTH" else [r for r in rows if r["model_version"] == ver]
    q0, t0, f0 = board(rs, 0)
    q1, t1, f1 = board(rs, 1)
    print(f"\n## {ver}")
    print(f"  qualified (one per player): live {fmt(q0)} → candidate {fmt(q1)}")
    print(f"  top-10 list per book-slate: live {fmt(t0)} → candidate {fmt(t1)}")
    print(f"  top-4 (slip pool):          live {fmt(f0)} → candidate {fmt(f1)}")
    gone = [r for r in t0 if r not in t1]
    new = [r for r in t1 if r not in t0]
    print(f"  top-10 rows dropped {len(gone)} ({fmt(gone)}), added {len(new)} ({fmt(new)})")
    fq = [r for r in q0 if r["_flux"]]
    print(f"  live qualified rows with role flux: {fmt(fq)}")
# projection error is untouched by construction; the shown (calibrated) % too.
