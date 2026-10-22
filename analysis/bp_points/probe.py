"""One unplayed matchup through the fitted break-rate models and the production
mixture, from the replay's end-of-corpus state (records_h365_state.pkl).
usage: python probe.py <stat_corpus.jsonl> "<returner>" "<server>" <surface> <indoor 0/1> <line> <p_returner_wins>"""
import json
import math
import os
import pickle
import sys

import numpy as np

sys.path.insert(0, r"E:\baseline\backend")
from src.calculations import props as PR  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
st = pickle.load(open(os.path.join(HERE, "records_h365_state.pkl"), "rb"))
prm = json.load(open(os.path.join(HERE, "fit_params.json")))
corpus, rname, sname, surf, ind, line, p_ret = sys.argv[1:8]
ind, line, p_ret = int(ind), float(line), float(p_ret)
ids = {}
for l in open(corpus, encoding="utf-8"):
    r = json.loads(l)
    ids[r["hn"]] = (r["h"], r["tour"])
    ids[r["an"]] = (r["a"], r["tour"])
(R, tour), (S, _) = ids[rname], ids[sname]
now = st["end"]
lam = math.log(2) / (365 * 86400.0)
io = ("HardIn" if ind else "HardOut") if surf == "Hard" else surf


def acc(d, k, w):
    v = d.get(k)
    if v is None:
        return [0.0] * w
    f = math.exp(-lam * max(0.0, now - v[-1]))
    return [x * f for x in v[:-1]]


def mu(lvl):
    p = st["POP"].get((tour, lvl))
    return p[0] / p[1]


mu_all, mu_s, mu_io, mu_ref = mu("All"), mu(surf), mu(io), mu("lvl2")
K1, K2, _ = prm["K"]["naive"]
nr = [acc(st["NR"], (R, k), 2) for k in ("All", surf)]
ns = [acc(st["NS"], (S, k), 2) for k in ("All", surf)]


def naive(d):
    rA = (d[0][0] + K1 * mu_all) / (d[0][1] + K1)
    return (d[1][0] + K2 * rA * mu_s / mu_all) / (d[1][1] + K2)


r_n, s_n = naive(nr), naive(ns)
w = prm["w"]["naive"]
rate_naive = math.exp(w[0] + w[1] * math.log(r_n / mu_s) + w[2] * math.log(s_n / mu_s) + w[3] * math.log(mu_io)
                      + w[4] * (tour == "WTA"))
J1, J2, J3 = prm["K"]["joint"]


def joint(d, key):
    bA, eA, _ = acc(d, (key, "All"), 3)
    bS, eS, _ = acc(d, (key, surf), 3)
    bI, eI, _ = acc(d, (key, io), 3)
    fA = (bA + J1) / (eA + J1)
    fS = (bS + J2 * fA) / (eS + J2)
    return (bI + J3 * fS) / (eI + J3) if surf == "Hard" else fS


fr, fs = joint(st["JR"], R), joint(st["JS"], S)
w = prm["w"]["joint"]
rate_joint = math.exp(w[0] + w[1] * math.log(max(fr, .05)) + w[2] * math.log(max(fs, .05)) + w[3] * math.log(mu_io)
                      + w[4] * (tour == "WTA"))
print(f"{rname} returning v {sname} | {surf} indoor={ind} | tour break rate/return game {mu_ref:.3f} (tour level)")
print(f"  {rname}: raw break rate {r_n:.3f}/RG, joint returner factor {fr:.2f} | "
      f"{sname}: raw concession {s_n:.3f}/SG, joint server factor {fs:.2f}")
for k, rate in (("naive", rate_naive), ("joint", rate_joint)):
    base = PR._BP_BASE_POP[tour] * rate / mu_ref
    out = PR.bp_scenario_mixture(p_ret, line, base, tour, "best_of_3")
    print(f"  {k}: {rate:.3f} breaks/RG -> base {base:.2f} | P(over {line}) {out['p_over']:.3f} | "
          f"mixture mean {out['mixture_mean']:.2f}")
