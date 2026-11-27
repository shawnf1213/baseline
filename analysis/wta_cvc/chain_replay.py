"""WTA Break Points Won: a walk-forward REPLAY of the live chain's level (the
C1-C6 base the WTA mixture scales), next to the opponent-adjusted rate, on the
stat corpus through 11/27. READ-ONLY research (operator 11/27: "womens low tier
challenger break points needs to be looked at and calibrated").

The live chain reads per-player Sofascore averages over the newest 50 matches
with statistics (src/calculations/props.project_break_points, BP mode):
  C1 = 0.5 x opp BP faced/match (surface, shrunk to the WTA tour average by n,
           floored) x the returner factor 1 + 0.646 (career return games won /
           32 - 1), clamped 0.75-1.35
     + 0.5 x this player's chances created/match (opponent-hold weighted
           1.3 / 0.7 at 68 / 53) x the forward factor (opp hold > 68 -> 0.85,
           < 53 -> 1.10; rank > 100 -> x1.10; clamped 0.85-1.10)
  C3 = conversion %: 0.6 surface + 0.4 all, cap 52
  C6 = clay 1.025 (generic clay), grass by the opponent's first-serve points won
  base = C1 x C3 x C6
Not replayed: Tennis Abstract's conversion blend, head-to-head, the tiebreak
signal; rank > 100 is read as a 365-day level below 1.5 (no ranks in the corpus).

Writes chain_records.pkl: one row per returner-side of every WTA best-of-three
match with statistics for both sides since 2025-07-01."""
import bisect
import collections
import json
import math
import pickle
import re

T = r"D:\claude-tmp\claude\9cd73c0fba3c2402\e8d667b1-a1a0-4c03-a151-233c281e0f94\scratchpad\tennis"
LV = {"ATP": 2, "WTA": 2, "Challenger": 1, "WTA 125": 1, "ITF Men": 0, "ITF Women": 0}
SET_RE = re.compile(r"(\d+)-(\d+)")
TOUR_AVG_BP = {"Clay": 8.0, "Hard": 7.0, "Grass": 6.0}
C1_FLOOR = {"Clay": 0.55, "Hard": 0.50, "Grass": 0.25}
RET_REF, HOLD_REF, RET_K = 32.0, 68.0, 0.646
WIN = 50
EVAL_FROM = "2025-01-01"

# ── every WTA result (levels, Elo): stat corpus + results pulls, one row per event ──
res = {}
stat = {}
for line in open("stat_corpus_1127.jsonl", encoding="utf-8"):
    x = json.loads(line)
    if x.get("tour") != "WTA" or x.get("sc") != 100 or x.get("w") not in (1, 2):
        continue
    stat[x["e"]] = x
    res[x["e"]] = x
for path in (T + r"\corpus_2025.json", "results_1001.json"):
    for x in json.load(open(path, encoding="utf-8")):
        if x.get("tour") != "WTA" or x.get("sc") != 100 or x.get("w") not in (1, 2) or not x.get("ts"):
            continue
        res.setdefault(x["e"], x)
timeline = sorted(res.values(), key=lambda x: (x["ts"], x["e"]))
print("WTA results", len(timeline), "with statistics", len(stat))

# ── state ──
lvq = collections.defaultdict(collections.deque)
lvc = collections.defaultdict(lambda: [0, 0, 0])
elo, elo_n = collections.defaultdict(lambda: 1500.0), collections.defaultdict(int)
win = collections.defaultdict(collections.deque)          # pid -> last 50 stat matches (dicts)
career = collections.defaultdict(lambda: [0.0, 0.0])      # pid -> [breaks, return games]
wver = collections.defaultdict(int)                        # pid -> window version (cache key)
_hold_cache = {}


def surf_hold(pid, surf):
    k = (pid, surf, wver[pid])
    if k not in _hold_cache:
        ms = [m for m in win[pid] if m["surf"] == surf]
        sv = sum(m["sg"] for m in ms)
        _hold_cache[k] = (100.0 * (1 - sum(m["conc"] for m in ms) / sv)) if sv else None
    return _hold_cache[k]


def level(pid, ts):
    q, c = lvq[pid], lvc[pid]
    while q and q[0][0] < ts - 365 * 86400:
        _, lv = q.popleft()
        c[lv] -= 1
    n = sum(c)
    return ((2.0 * c[2] + c[1]) / n) if n >= 5 else None


def agg(pid, surf):
    """Sofascore-like averages over the newest 50 stat matches: (surface, all)."""
    out = {}
    for key, ms in (("s", [m for m in win[pid] if m["surf"] == surf]), ("a", list(win[pid]))):
        n = len(ms)
        if not n:
            out[key] = None
            continue
        sv = sum(m["sg"] for m in ms)
        rg = sum(m["rg"] for m in ms)
        ro = sum(m["ro"] for m in ms)
        out[key] = {"n": n, "faced": sum(m["faced"] for m in ms) / n,
                    "hold": (100.0 * (1 - sum(m["conc"] for m in ms) / sv)) if sv else None,
                    "rgw": (100.0 * sum(m["brk"] for m in ms) / rg) if rg else None,
                    "conv": (100.0 * sum(m["brk"] for m in ms) / ro) if ro else None,
                    "df": sum(m["df"] for m in ms) / n,
                    "fsw": (100.0 * sum(m["fsw"] for m in ms) / max(1.0, sum(m["fst"] for m in ms))),
                    "gen": [(m["opp"], m["ro"]) for m in ms]}
    return out


def chain(R, S, surf, ts, lvl_s):
    """The live chain's C1-C6 base for returner R against server S (pre-match)."""
    pr, ps = agg(R, surf), agg(S, surf)
    if not pr["a"] or not ps["a"]:
        return None
    tavg = TOUR_AVG_BP.get(surf, 7.0)
    # C1 server half: the opponent's BP faced per match
    o_s, o_a = ps["s"], ps["a"]
    if o_s and o_s["faced"] >= tavg * 0.25:
        n = o_s["n"]
        w = 1.0 if n >= 10 else 0.60 if n >= 5 else 0.40 if n >= 3 else 0.20
        c1 = w * o_s["faced"] + (1 - w) * tavg
    elif o_a and o_a["faced"] >= tavg * 0.25:
        c1 = o_a["faced"]
    else:
        c1 = tavg
    if (o_s or o_a)["df"] > 4.0 and c1 < 5.0:
        c1 += 0.4
    c1 = max(c1, tavg * C1_FLOOR.get(surf, 0.50))
    car_b, car_rg = career[R]
    car_rgw = 100.0 * car_b / car_rg if car_rg else None
    srv_f = (max(0.75, min(1.35, 1.0 + RET_K * (car_rgw / RET_REF - 1.0)))
             if car_rgw else 1.0)
    # C1 returner half: chances created, opponent-hold weighted
    gen = None
    src = (pr["s"] or {}).get("gen") or []
    if src:
        num = den = 0.0
        for oid, ro in src:
            oh = surf_hold(oid, surf) if win.get(oid) else None
            wq = 1.3 if (oh is not None and oh > HOLD_REF) else 0.7 if (oh is not None and oh < HOLD_REF - 15) else 1.0
            num += wq * ro
            den += wq
        gen = num / den if den else None
    opp_hold = (o_s or o_a)["hold"]
    fwd = 1.0
    if opp_hold is not None and opp_hold > HOLD_REF:
        fwd = 0.85
    elif opp_hold is not None and opp_hold < HOLD_REF - 15:
        fwd = 1.10
    if lvl_s is not None and lvl_s < 1.5:          # proxy for "opponent ranked outside 100"
        fwd *= 1.10
    fwd = max(0.85, min(1.10, fwd))
    srv_half = c1 * srv_f
    C1 = 0.5 * srv_half + 0.5 * gen * fwd if gen else srv_half
    # C3 conversion
    cs, ca = (pr["s"] or {}).get("conv"), (pr["a"] or {}).get("conv")
    conv = (0.6 * cs + 0.4 * ca) if (cs and ca) else (cs or ca or 42.0)
    conv = min(conv, 52.0)
    c6 = 1.025 if surf == "Clay" else 1.0
    if surf == "Grass":
        f1 = (o_s or o_a)["fsw"]
        c6 = 0.90 if f1 > 75 else 0.95 if f1 >= 65 else 1.0
    return {"base": C1 * conv / 100.0 * c6, "c1": C1, "srv_half": srv_half, "srv_f": srv_f, "gen": gen,
            "fwd": fwd, "conv": conv, "c1_raw": c1, "car_rgw": car_rgw, "opp_hold": opp_hold}


def side_stats(st, si):
    def g(name, j, s):
        v = st.get(name)
        return v[2 * s + j] if v and v[2 * s + j] is not None else None
    so = 1 - si
    faced, saved = g("break points saved", 1, si), g("break points saved", 0, si)
    ofaced, osaved = g("break points saved", 1, so), g("break points saved", 0, so)
    sg = g("service games played", 0, si)
    rg = g("return games played", 0, si) or g("service games played", 0, so)
    if None in (faced, saved, ofaced, osaved) or not sg or not rg or rg < 4 or sg < 4:
        return None
    fsp = st.get("first serve points")
    return {"faced": float(faced), "conc": float(faced - saved), "sg": float(sg), "ro": float(ofaced),
            "brk": float(ofaced - osaved), "rg": float(rg), "df": float(g("double faults", 0, si) or 0.0),
            "fsw": float(fsp[2 * si] or 0) if fsp else 0.0, "fst": float(fsp[2 * si + 1] or 0) if fsp else 0.0}


out = []
for x in timeline:
    ts, h, a, surf = x["ts"], x["h"], x["a"], x.get("surf")
    cat = x.get("cat") or "WTA"
    lv_ev = LV.get(cat, 2)
    lh, la_ = level(h, ts), level(a, ts)
    eh, ea = elo[h], elo[a]
    p_h = 1.0 / (1.0 + 10 ** ((ea - eh) / 400.0))
    st = (stat.get(x["e"]) or {}).get("st")
    sets = SET_RE.findall(x.get("score") or "")
    bo5 = len(sets) >= 4
    sides = [side_stats(st, 0), side_stats(st, 1)] if st else [None, None]
    if st and all(sides) and sets and not bo5 and x["day"] >= EVAL_FROM if "day" in x else False:
        for si in (0, 1):
            R, S = (h, a) if si == 0 else (a, h)
            lr, ls = (lh, la_) if si == 0 else (la_, lh)
            ch = chain(R, S, surf, ts, ls)
            if ch is None:
                continue
            won = (x["w"] == 1) == (si == 0)
            out.append({"e": x["e"], "ts": ts, "day": x["day"], "cat": cat, "lv_ev": lv_ev, "surf": surf,
                        "ind": x.get("ind"), "t": x.get("t"), "rnd": x.get("rnd"), "ret": R, "srv": S,
                        "lr": lr, "ls": ls, "p": p_h if si == 0 else 1.0 - p_h, "won": won,
                        "B": sides[si]["brk"], "RG": sides[si]["rg"], "sets": len(sets), **ch})
    # ── updates after the read ──
    if st and all(sides):
        for si in (0, 1):
            R = h if si == 0 else a
            m = dict(sides[si])
            m["surf"], m["opp"] = surf, (a if si == 0 else h)
            win[R].append(m)
            wver[R] += 1
            while len(win[R]) > WIN:
                win[R].popleft()
            career[R][0] += m["brk"]
            career[R][1] += m["rg"]
    s_h = 1.0 if x["w"] == 1 else 0.0
    for pid, s, pe in ((h, s_h, p_h), (a, 1.0 - s_h, 1.0 - p_h)):
        k = 250.0 / ((elo_n[pid] + 5) ** 0.4)
        elo[pid] += k * (s - pe)
        elo_n[pid] += 1
    for pid in (h, a):
        lvq[pid].append((ts, lv_ev))
        lvc[pid][lv_ev] += 1
print("records", len(out))
pickle.dump(out, open("chain_records.pkl", "wb"))
