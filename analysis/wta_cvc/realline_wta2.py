"""Real-line check (11/24), WTA Break Points Won. Live WTA = the C1-C6 chain's
level (per-player Sofascore averages, NOT opponent-adjusted) through the
fitted elastic mixture. Candidates, all on the same win probability, line and
outcome:
  W1  the opponent-adjusted rate (src/bp_points' replay, as the ATP uses)
  W2  W1 x the rolling level calibration (60 days, K 200, WTA bands)
  W3  W2 + the level split inside the elastic mixture
      (mu_s = A_s x ls x (scale / ls)^G_s x exp(H_s logit p); identical at level 2)
Priced plays: p comes from solving the live elastic mixture for the stored
P(over) AND the stored fair line (the chain's level is not stored). Posted
picks: the stored p_sel; live = the stored P(over)."""
import bisect
import collections
import datetime as dt
import json
import math
import pickle
import sys

import numpy as np

sys.path.insert(0, r"E:\baseline\backend")
from src.calculations import props as PR  # noqa: E402

recs = pickle.load(open("records_h365_1127.pkl", "rb"))
LVR = {"ATP": 2, "WTA": 2, "Challenger": 1, "WTA 125": 1, "ITF Men": 0, "ITF Women": 0}
RH = collections.defaultdict(list)
_T = r"D:/claude-tmp/claude/9cd73c0fba3c2402/e8d667b1-a1a0-4c03-a151-233c281e0f94/scratchpad/tennis"
_seen = set()
for _m in json.load(open(_T + r"\corpus_2025.json", encoding="utf-8")) + json.load(open("results_1001.json", encoding="utf-8")):
    if _m.get("e") in _seen:
        continue
    _seen.add(_m.get("e"))
    _lv = LVR.get(_m.get("cat"))
    if _lv is None or not _m.get("ts"):
        continue
    for _pid in (_m.get("h"), _m.get("a")):
        if _pid is not None:
            RH[_pid].append((float(_m["ts"]), _lv))
for _v in RH.values():
    _v.sort()


def rlevel(pid, ts):
    v = RH.get(pid) or []
    lo, hi = bisect.bisect_left(v, (ts - 365 * 86400, -1)), bisect.bisect_left(v, (ts, -1))
    xs = [x for _, x in v[lo:hi]]
    return (sum(xs) / len(xs)) if len(xs) >= 5 else None


def is_cvc(r):
    a, b = rlevel(r["ret"], r["ts"]), rlevel(r["srv"], r["ts"])
    return a is not None and b is not None and a < 1.5 and b < 1.5
W = (-0.6087466, 1.0235034, 1.0733207, 0.5684477, 0.2195588)
K1, K2, K3 = 30.0, 300.0, 300.0
D_DAYS, KCAL, BANDS = 60.0, 200.0, (0.75, 1.25, 1.75)
FIT0, SPLIT = 1719792000, 1767225600


def lvl(c, ev):
    n = sum(c)
    return (2.0 * c[2] + c[1]) / n if n else float(ev)


def factor(r, pre):
    bA, eA, nA = r.get(f"{pre}_All", [0, 0, 0])
    surf, io = r.get("surf"), r.get("io")
    bS, eS, _ = r.get(f"{pre}_{surf}", [0, 0, 0]) if surf in ("Hard", "Clay", "Grass") else (0, 0, 0)
    fA = (bA + K1) / (eA + K1)
    fS = (bS + K2 * fA) / (eS + K2)
    if surf == "Hard" and io:
        bI, eI, _ = r.get(f"{pre}_{io}", [0, 0, 0])
        return (bI + K3 * fS) / (eI + K3), nA
    return fS, nA


def rate(r):
    fr, nr = factor(r, "jr")
    fs, ns = factor(r, "js")
    if nr <= 0 or ns <= 0:
        return None
    k = r["io"] if r.get("io") in r["mu"] else (r["surf"] if r.get("surf") in r["mu"] else "All")
    return math.exp(W[0] + W[1] * math.log(max(fr, .05)) + W[2] * math.log(max(fs, .05))
                    + W[3] * math.log(r["mu"][k]) + W[4] * (r["tour"] == "WTA"))


band = lambda la: bisect.bisect(BANDS, la)  # noqa: E731
daily = collections.defaultdict(lambda: collections.defaultdict(lambda: [0.0, 0.0]))
index = {}
xs, ys, ws = [], [], []
for r in recs:
    if r["tour"] != "WTA":
        continue
    rt = rate(r)
    r["_rate"] = rt
    r["_la"] = 0.5 * (lvl(r["lv_r"], r["lv_ev"]) + lvl(r["lv_s"], r["lv_ev"]))
    r["_cvc"] = is_cvc(r)
    r["_cell"] = "cvc" if r["_cvc"] else band(r["_la"])
    index[(r["e"], str(r["ret"]))] = r
    if rt is not None:
        c = daily[r["_cell"]][int(r["ts"] // 86400)]
        c[0] += r["B"]
        c[1] += rt * r["RG"]
    if FIT0 <= r["ts"] < SPLIT:
        xs.append(2.0 - r["_la"])
        ys.append(r["B"])
        ws.append(r["RG"] * r["mu_tourlvl"])
xs, ys, ws = np.array(xs), np.array(ys), np.array(ws)
a_w = 0.0
for _ in range(50):
    mu = ws * np.exp(a_w * xs)
    a_w += np.sum((ys - mu) * xs) / np.sum(mu * xs * xs)
print(f"WTA level curve ls(L) = exp({a_w:.4f} (2 - L)): ls(1) {math.exp(a_w):.3f}")
days = {b: sorted(v) for b, v in daily.items()}


def cal(b, day):
    num = den = 0.0
    ds = days.get(b) or []
    for d in ds[bisect.bisect_left(ds, day - D_DAYS):bisect.bisect_left(ds, day)]:
        num += daily[b][d][0]
        den += daily[b][d][1]
    return (num + KCAL) / (den + KCAL)


def elastic(p, line, base, ls=1.0):
    """the live WTA elastic mixture, optionally with the level split."""
    p = max(0.02, min(0.98, p))
    p3w, p3l = PR._scenario_p3(p, PR._PTGW_SCEN_FIT["WTA"], tour="WTA")
    pr = {"S1": p * (1 - p3w), "S2": p * p3w, "S3": (1 - p) * p3l, "S4": (1 - p) * (1 - p3l)}
    scale = max(PR._BP_SCALE_LO, min(PR._BP_SCALE_HI, base / PR._BP_BASE_POP["WTA"]))
    z = max(-PR._BP_ELASTIC_Z, min(PR._BP_ELASTIC_Z, math.log(p / (1 - p))))
    po = mm = 0.0
    for s in ("S1", "S2", "S3", "S4"):
        A, G, H, PHI = PR._BP_ELASTIC["WTA"][s]
        mu = A * ls * (scale / ls) ** G * math.exp(H * z)
        po += pr[s] * PR._count_sf(line, mu, math.sqrt(PHI * mu))
        mm += pr[s] * mu
    return po, mm


def median(fn):
    lo, hi = 0.0, 20.0
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if fn(mid) > 0.5 else (lo, mid)
    return 0.5 * (lo + hi)


def solve_p(po_t, fair_t, line):
    best = None
    for p in np.linspace(0.04, 0.96, 47):
        for base in np.linspace(1.5, 9.0, 61):
            po = elastic(p, line, base)[0]
            if abs(po - po_t) > 0.06:
                continue
            f = median(lambda x: elastic(p, x, base)[0])
            err = (po - po_t) ** 2 * 25 + (f - fair_t) ** 2
            if best is None or err < best[0]:
                best = (err, p, base)
    return best


rows = []
pp = json.load(open("priced_plays.json", encoding="utf-8"))
for p in pp:
    if (p.get("prop_type") != "Break Points Won" or p.get("tour") != "WTA" or p.get("status") != "graded"
            or p.get("actual") is None or p.get("p_over") is None):
        continue
    r = index.get((int(p["event_id"]), str(p["player_id"])))
    if not r or r["_rate"] is None:
        rows.append(dict(src="pp", missing=True))
        continue
    line, act = float(p["line"]), float(p["actual"])
    sol = solve_p(float(p["p_over"]), float(p["final"]), line)
    if sol is None:
        rows.append(dict(src="pp", missing=True))
        continue
    _, ps, chain_base = sol
    base = PR._BP_BASE_POP["WTA"] * r["_rate"] / r["mu_tourlvl"]
    c = cal(r["_cell"], int(r["ts"] // 86400))
    ls = math.exp(a_w * (2.0 - r["_la"]))
    rows.append(dict(src="pp", missing=False, cvc=r["_cvc"], ver=p.get("model_version"), ev=r["lv_ev"], line=line, act=act, p=ps, chain=chain_base,
                     joint=base, c=c, po=(float(p["p_over"]), elastic(ps, line, base)[0],
                                          elastic(ps, line, base * c)[0], elastic(ps, line, base * c, ls)[0])))

js = json.load(open("record.json", encoding="utf-8"))
ppi = collections.defaultdict(list)
for p in pp:
    if p.get("prop_type") == "Break Points Won" and p.get("start_ts") and p.get("tour") == "WTA":
        ppi[(p["player"], float(p["line"]))].append((p["start_ts"], p))
for q in js.get("picks") or []:
    if q.get("prop_type") != "Break Points Won" or q.get("excluded_from_record"):
        continue
    res = str(q.get("result") or "").upper()[:1]
    mi = q.get("model_inputs") or {}
    if isinstance(mi, str):
        try:
            mi = json.loads(mi)
        except Exception:  # noqa: BLE001
            mi = {}
    if res not in ("W", "L") or mi.get("p_sel") is None or mi.get("bp_p_over") is None:
        continue
    cands = ppi.get((q.get("player"), float(q.get("line") or -1))) or []
    if not cands:
        continue
    t0 = dt.datetime.fromisoformat(str(q["generated_at"])[:19]).timestamp()
    ts_, pr = min(cands, key=lambda t: abs(t[0] - t0))
    if abs(ts_ - t0) > 3 * 86400:
        continue
    r = index.get((int(pr["event_id"]), str(pr["player_id"])))
    if not r or r["_rate"] is None:
        continue
    line, act, ps = float(q["line"]), float(q["result_value"]), float(mi["p_sel"])
    base = PR._BP_BASE_POP["WTA"] * r["_rate"] / r["mu_tourlvl"]
    c = cal(r["_cell"], int(r["ts"] // 86400))
    ls = math.exp(a_w * (2.0 - r["_la"]))
    rows.append(dict(src="posted", missing=False, cvc=r["_cvc"], ver=q.get("model_version"), ev=r["lv_ev"], line=line, act=act, p=ps, c=c,
                     po=(float(mi["bp_p_over"]), elastic(ps, line, base)[0], elastic(ps, line, base * c)[0],
                         elastic(ps, line, base * c, ls)[0])))
NAMES = ("live chain", "W1 joint", "W2 joint+cal", "W3 +level split")


def score(sel, label):
    sel = [x for x in sel if not x.get("missing") and x["act"] != x["line"]]
    if not sel:
        return
    y = np.array([x["act"] > x["line"] for x in sel])
    msg = [f"{label:30} n={len(sel):3} over-rate {y.mean():.3f}"]
    for k, nm in enumerate(NAMES):
        po = np.clip(np.array([x["po"][k] for x in sel]), 1e-4, 1 - 1e-4)
        msg.append(f"{nm}: P {po.mean():.3f} hit {((po >= .5) == y).mean():.3f} Brier {np.mean((po - y) ** 2):.4f}")
    print(" | ".join(msg))


pr_ = [x for x in rows if x["src"] == "pp"]
po_ = [x for x in rows if x["src"] == "posted"]
print(f"priced WTA BP: {len(pr_)} (joined {sum(1 for x in pr_ if not x['missing'])}); posted WTA BP joined: {len(po_)}")
for nm, part in (("PRICED (selection-free)", pr_), ("POSTED", po_)):
    score(part, nm)
    score([x for x in part if not x.get("missing") and x["ev"] == 1], "  WTA 125 events")
    score([x for x in part if not x.get("missing") and x["ev"] == 2], "  tour events")
ok = [x for x in pr_ if not x.get("missing")]
if ok:
    print("priced: chain level (solved) vs opponent-adjusted level, mean:",
          f"125 {np.mean([x['chain'] for x in ok if x['ev'] == 1]):.2f} v {np.mean([x['joint'] for x in ok if x['ev'] == 1]):.2f};",
          f"tour {np.mean([x['chain'] for x in ok if x['ev'] == 2]):.2f} v {np.mean([x['joint'] for x in ok if x['ev'] == 2]):.2f}")

print("== BY MODEL VERSION (never pooled)")
for ver in sorted({x.get("ver") for x in rows if not x.get("missing")}, key=str):
    for src in ("pp", "posted"):
        sel = [x for x in rows if not x.get("missing") and x.get("ver") == ver and x["src"] == src]
        score(sel, f"{src} {ver}")
        score([x for x in sel if x["cvc"]], f"   C-v-C {ver}")
        score([x for x in sel if not x["cvc"]], f"   not C-v-C {ver}")
