"""
Walk-forward replay for the Break Points Won level rebuild (level program step
2, operator 2026-10-22: "a player's stats ... weighted by the level of the
opponents they were earned against").

The unit is the RETURN GAME: a break point converted ends the service game,
so Break Points Won = breaks = the server's break points faced minus saved
(the corpus's "break points saved" item carries both; it reproduces the
"break points converted" item exactly).

ONE PASS, IN DATE ORDER, EVERY NUMBER FROM BEFORE ITS MATCH. For each
returner-side record of a completed match it stores

  * NAIVE sums — the returner's own breaks per return game and the server's
    own breaks conceded per service game, decayed, at all-surface and surface
    level, NOT adjusted for the opponents they were earned against: the method
    the production chain uses (it multiplies per-player Sofascore averages,
    and its own comment says "return rates are not opponent-adjusted");
  * JOINT sums — the same counts against EXPECTATION: a returner's breaks over
    the breaks his/her servers would have conceded to an average returner,
    and a server's breaks conceded over what his/her returners would have
    broken an average server, both on one scale from ITF to tour;
  * each side's level mix over the previous 365 days, the tour means, the
    event's level, the actuals (breaks, return games, chances), the match's
    scenario facts (won, sets, games) and a trailing-10 line.

Reads the stat-corpus export only. Writes records.pkl beside this file.
usage: python replay.py <stat_corpus.jsonl> [half_life_days]
"""
import collections
import json
import math
import os
import pickle
import re
import sys
import time

CORPUS = sys.argv[1]
H_DAYS = float(sys.argv[2]) if len(sys.argv) > 2 else 365.0
LAM = math.log(2) / (H_DAYS * 86400.0)
WINDOW = 365 * 86400
LV = {"ATP": 2, "WTA": 2, "Challenger": 1, "WTA 125": 1, "ITF Men": 0, "ITF Women": 0}
SURFS = ("Hard", "Clay", "Grass")
GS = ("australian open", "roland garros", "french open", "wimbledon", "us open")
SET_RE = re.compile(r"(\d+)-(\d+)")
K_ACC = 30.0              # pseudo return games inside the joint accumulators
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"records_h{int(H_DAYS)}_1127.pkl")


class Acc:
    """Exponentially decayed sums keyed by anything."""
    __slots__ = ("d", "lam")

    def __init__(self, lam):
        self.d, self.lam = {}, lam

    def get(self, k, now, width):
        v = self.d.get(k)
        if v is None:
            return [0.0] * width
        f = math.exp(-self.lam * max(0.0, now - v[-1]))
        return [x * f for x in v[:-1]]

    def add(self, k, now, vals):
        cur = self.get(k, now, len(vals))
        self.d[k] = [a + b for a, b in zip(cur, vals)] + [now]


def main():
    t0 = time.time()
    rows = []
    for line in open(CORPUS, encoding="utf-8"):
        r = json.loads(line)
        if r.get("sc") != 100 or r.get("tour") not in ("ATP", "WTA") or r.get("w") not in (1, 2):
            continue
        rows.append(r)
    rows.sort(key=lambda r: (r["ts"], r["e"]))
    print(f"matches {len(rows)} loaded in {time.time() - t0:.0f}s", flush=True)

    NR = Acc(LAM)          # (pid, lvl) -> [breaks, return games]            naive returner
    NS = Acc(LAM)          # (pid, lvl) -> [breaks conceded, service games]   naive server
    JR = Acc(LAM)          # (pid, lvl) -> [breaks, expected breaks, return games]   joint returner
    JS = Acc(LAM)          # (pid, lvl) -> [conceded, expected conceded, service games] joint server
    POP = {}               # (tour, lvl) -> [breaks, return games]
    lvq = collections.defaultdict(collections.deque)
    lvc = collections.defaultdict(lambda: [0, 0, 0])
    hist_b = collections.defaultdict(lambda: collections.deque(maxlen=10))
    out = []

    def levels(pid, ts):
        q, c = lvq[pid], lvc[pid]
        while q and q[0][0] < ts - WINDOW:
            _, l = q.popleft()
            c[l] -= 1
        return list(c)

    def mu(tour, lvl):
        p = POP.get((tour, lvl))
        if p and p[1] > 2000:
            return p[0] / p[1]
        p = POP.get((tour, "All"))
        return p[0] / p[1] if p and p[1] > 2000 else (0.20 if tour == "ATP" else 0.30)

    def jfac(acc, pid, lvl, ts):
        b, e, _ = acc.get((pid, lvl), ts, 3)
        return (b + K_ACC * 0.25) / (e + K_ACC * 0.25)      # shrunk toward 1 inside the replay

    for x in rows:
        ts, tour, surf, cat = x["ts"], x["tour"], x.get("surf"), x.get("cat") or x["tour"]
        st = x.get("st") or {}
        ind = 1 if x.get("ind") else 0
        io = ("HardIn" if ind else "HardOut") if surf == "Hard" else surf
        lv_ev = LV.get(cat, 2)
        h, a, w = x["h"], x["a"], x["w"]
        sets = [(int(p), int(q)) for p, q in SET_RE.findall(x.get("score") or "")]
        tname = (x.get("t") or "").lower()
        bo5 = len(sets) >= 4 or (tour == "ATP" and any(g in tname for g in GS)
                                 and "qualif" not in (x.get("rnd") or "").lower() and "qualif" not in tname)
        gh, ga = sum(p for p, q in sets), sum(q for p, q in sets)

        def g(name, j, si):
            v = st.get(name)
            return v[2 * si + j] if v and v[2 * si + j] is not None else None

        sides = []
        for si in (0, 1):
            R, S = (h, a) if si == 0 else (a, h)
            so = 1 - si                                  # the server's side index
            saved, faced = g("break points saved", 0, so), g("break points saved", 1, so)
            rg = g("return games played", 0, si) or g("service games played", 0, so)
            if faced is None or saved is None or not rg or rg < 4:
                sides.append(None)
                continue
            sides.append((R, S, float(faced - saved), float(faced), float(rg)))
        ok = all(s is not None for s in sides)
        lvl_keys = ["All"] + ([surf] if surf in SURFS else []) + ([io] if surf == "Hard" else [])

        # ── PRE-MATCH reads ──
        if ok and sets:
            lr = {h: levels(h, ts), a: levels(a, ts)}
            for si, (R, S, B, C, RG) in enumerate(sides):
                won = (w == 1) == (si == 0)
                gw, gl = (gh, ga) if si == 0 else (ga, gh)
                need = 3 if bo5 else 2
                sw = need if won else len(sets) - need
                rec = {"e": x["e"], "ts": ts, "day": x["day"], "tour": tour, "cat": cat, "lv_ev": lv_ev, "surf": surf,
                       "io": io, "ind": ind, "bo5": bo5, "t": x.get("t"), "rnd": x.get("rnd"), "score": x.get("score"), "h": h, "a": a, "ret": R, "srv": S, "home": si == 0,
                       "B": B, "C": C, "RG": RG, "won": won, "sets": len(sets), "sw": sw, "gw": gw, "gl": gl,
                       "lv_r": lr[R], "lv_s": lr[S],
                       "line": (math.floor(sum(hist_b[R]) / len(hist_b[R])) + 0.5) if len(hist_b[R]) >= 5 else None,
                       "mu": {k: mu(tour, k) for k in ("All", surf, io) if k},
                       "mu_tourlvl": mu(tour, "lvl2")}
                for k in ("All", surf, io):
                    if not k:
                        continue
                    rec[f"nr_{k}"] = NR.get((R, k), ts, 2)
                    rec[f"ns_{k}"] = NS.get((S, k), ts, 2)
                    rec[f"jr_{k}"] = JR.get((R, k), ts, 3)
                    rec[f"js_{k}"] = JS.get((S, k), ts, 3)
                out.append(rec)

        # ── UPDATE (after the read) ──
        if ok:
            for si, (R, S, B, C, RG) in enumerate(sides):
                for k in lvl_keys:
                    m = mu(tour, k)
                    fs = jfac(JS, S, k, ts)            # the server's current concession factor
                    fr = jfac(JR, R, k, ts)            # the returner's current break factor
                    NR.add((R, k), ts, [B, RG])
                    NS.add((S, k), ts, [B, RG])
                    JR.add((R, k), ts, [B, RG * m * fs, RG])
                    JS.add((S, k), ts, [B, RG * m * fr, RG])
                    p = POP.setdefault((tour, k), [0.0, 0.0])
                    p[0] += B
                    p[1] += RG
                if lv_ev == 2:
                    p = POP.setdefault((tour, "lvl2"), [0.0, 0.0])
                    p[0] += B
                    p[1] += RG
                hist_b[R].append(B)
        for pid in (h, a):
            lvq[pid].append((ts, lv_ev))
            lvc[pid][lv_ev] += 1
    print(f"records {len(out)} in {time.time() - t0:.0f}s", flush=True)
    print("population break rate per return game:",
          {f"{t}|{k}": round(v[0] / v[1], 4) for (t, k), v in sorted(POP.items()) if v[1] > 0})
    pickle.dump(out, open(OUT, "wb"))
    if os.getenv("BP_REPLAY_STATE"):
        # the end-of-corpus accumulators, for probing a matchup that has not been played
        pickle.dump({"NR": NR.d, "NS": NS.d, "JR": JR.d, "JS": JS.d, "POP": POP, "end": rows[-1]["ts"],
                     "levels": {k: list(v) for k, v in lvc.items()}},
                    open(OUT.replace(".pkl", "_state.pkl"), "wb"))


if __name__ == "__main__":
    main()
