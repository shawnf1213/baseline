"""Real-line check (11/24) of the ATP Break Points Won candidate — the rolling
level calibration (60 days, K 200, bands by the mean 365-day level) and the
level-separated mixture — against live, on every graded ATP BP priced play
(cache 'pp:', selection-free, 10/18+) and every posted ATP BP pick that can
be joined to its match. The live level is rebuilt by the walk-forward replay
through 11/24 (records_h365_1124.pkl, factors read BEFORE the match); the
win probability is the one production used: stored p_sel for posted picks,
and for priced plays the p that makes the live mixture return the stored
P(over) at the stored line (the hold overlay is not stored, so this is close,
not exact). Same p, line and outcome for both; only the level and the
mixture's level split differ."""
import bisect
import collections
import json
import math
import pickle
import sys

import numpy as np

sys.path.insert(0, r"E:\baseline\backend")
from src.calculations import props as PR  # noqa: E402

recs = pickle.load(open("records_h365_1124.pkl", "rb"))
W = (-0.6087466, 1.0235034, 1.0733207, 0.5684477, 0.2195588)
K1, K2, K3 = 30.0, 300.0, 300.0
A_LVL, D_DAYS, KCAL, BANDS = 0.1519, 60.0, 200.0, (0.75, 1.25, 1.75)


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
for r in recs:
    rt = rate(r)
    r["_rate"] = rt
    r["_la"] = 0.5 * (lvl(r["lv_r"], r["lv_ev"]) + lvl(r["lv_s"], r["lv_ev"]))
    index[(r["e"], str(r["ret"]))] = r
    if r["tour"] == "ATP" and not r["bo5"] and rt is not None:
        c = daily[band(r["_la"])][int(r["ts"] // 86400)]
        c[0] += r["B"]
        c[1] += rt * r["RG"]
days = {b: sorted(v) for b, v in daily.items()}


def cal(b, day):
    num = den = 0.0
    ds = days.get(b) or []
    for d in ds[bisect.bisect_left(ds, day - D_DAYS):bisect.bisect_left(ds, day)]:
        num += daily[b][d][0]
        den += daily[b][d][1]
    return (num + KCAL) / (den + KCAL)


def cand(p, line, base, la):
    ls = math.exp(A_LVL * (2.0 - la))
    scale = max(PR._BP_SCALE_LO, min(PR._BP_SCALE_HI, base / PR._BP_BASE_POP["ATP"]))
    m = scale / ls
    p3w, p3l = PR._scenario_p3(p, PR._PTGW_SCEN_FIT["ATP"], tour="ATP")
    pr = {"S1": p * (1 - p3w), "S2": p * p3w, "S3": (1 - p) * p3l, "S4": (1 - p) * (1 - p3l)}
    po = mm = 0.0
    for s in ("S1", "S2", "S3", "S4"):
        mu0, sd0 = PR._BP_SCEN_FIT["ATP"]["scen"][s]
        f = scale if s in ("S1", "S2") else ls * (1.0 + (m - 1.0) * PR.BP_LOSS_MATCHUP_WEIGHT)
        po += pr[s] * PR._count_sf(line, mu0 * f, sd0 * math.sqrt(f))
        mm += pr[s] * mu0 * f
    return po, mm


def median(fn):
    lo, hi = 0.0, 15.0
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if fn(mid) > 0.5 else (lo, mid)
    return 0.5 * (lo + hi)


def invert_p(target, line, base):
    lo, hi = 0.02, 0.98
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        if PR.bp_scenario_mixture(mid, line, base, "ATP")["p_over"] < target:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


out = []
pp = json.load(open("priced_plays.json", encoding="utf-8"))
for p in pp:
    if (p.get("prop_type") != "Break Points Won" or p.get("tour") != "ATP" or p.get("status") != "graded"
            or p.get("actual") is None or p.get("p_over") is None):
        continue
    r = index.get((int(p["event_id"]), str(p["player_id"])))
    if not r or r["_rate"] is None or r["bo5"]:
        out.append(dict(src="pp", missing=True))
        continue
    base = PR._BP_BASE_POP["ATP"] * r["_rate"] / r["mu_tourlvl"]
    line, act = float(p["line"]), float(p["actual"])
    ps = invert_p(float(p["p_over"]), line, base)
    c = cal(band(r["_la"]), int(r["ts"] // 86400))
    po_c, mm_c = cand(ps, line, base * c, r["_la"])
    out.append(dict(src="pp", missing=False, ver=p.get("model_version"), day=r["day"], ev=r["lv_ev"], line=line, act=act, p=ps, c=c,
                    po_live=float(p["p_over"]), fair_live=float(p["final"]), po_c=po_c,
                    fair_c=median(lambda x: cand(ps, x, base * c, r["_la"])[0]),
                    who=f"{p['player']} v {p['opponent']}"))

# posted ATP BP picks: join to the priced play (same player, day, line) for the ids
js = json.load(open("record.json", encoding="utf-8"))
ppi = {}
for p in pp:
    if p.get("prop_type") == "Break Points Won" and p.get("start_ts"):
        import datetime as dt
        d = dt.datetime.utcfromtimestamp(p["start_ts"]).strftime("%Y-%m-%d")
        ppi.setdefault((p["player"], float(p["line"])), []).append((p["start_ts"], p))
posted = []
for k in ("picks",):
    for q in js.get(k) or []:
        if q.get("prop_type") != "Break Points Won" or q.get("excluded_from_record"):
            continue
        res = str(q.get("result") or "").upper()[:1]
        mi = q.get("model_inputs") or {}
        if isinstance(mi, str):
            try:
                mi = json.loads(mi)
            except Exception:  # noqa: BLE001
                mi = {}
        if res not in ("W", "L") or mi.get("p_sel") is None or q.get("result_value") is None:
            continue
        cands = ppi.get((q.get("player"), float(q.get("line") or -1))) or []
        if not cands:
            posted.append(dict(missing=True, tour=None))
            continue
        _, pr = min(cands, key=lambda t: abs(t[0] - dt.datetime.fromisoformat(str(q["generated_at"])[:19]).timestamp()))
        if pr.get("tour") != "ATP":
            continue
        r = index.get((int(pr["event_id"]), str(pr["player_id"])))
        if not r or r["_rate"] is None or r["bo5"]:
            posted.append(dict(missing=True, tour="ATP"))
            continue
        base = PR._BP_BASE_POP["ATP"] * r["_rate"] / r["mu_tourlvl"]
        line, act, ps = float(q["line"]), float(q["result_value"]), float(mi["p_sel"])
        c = cal(band(r["_la"]), int(r["ts"] // 86400))
        lean = str(q.get("lean") or "").upper()
        po_l = PR.bp_scenario_mixture(ps, line, base, "ATP")["p_over"]
        po_c, _ = cand(ps, line, base * c, r["_la"])
        posted.append(dict(missing=False, ver=q.get("model_version"), day=r["day"], ev=r["lv_ev"], line=line, act=act, lean=lean, res=res,
                           po_live=po_l, po_stored=float(mi.get("bp_p_over") or np.nan), po_c=po_c, c=c,
                           who=f"{q.get('player')} ({q.get('player_rank')}) v {q.get('opponent')} ({q.get('opponent_rank')})"))


def score(rows, label, lean_key=None):
    rows = [x for x in rows if not x.get("missing") and x["act"] != x["line"]]
    if not rows:
        print(label, "none")
        return
    y = np.array([x["act"] > x["line"] for x in rows])
    msg = [f"{label:44} n={len(rows):3} over-rate {y.mean():.3f}"]
    for nm, key in (("live", "po_live"), ("candidate", "po_c")):
        po = np.clip(np.array([x[key] for x in rows]), 1e-4, 1 - 1e-4)
        msg.append(f"{nm}: mean P(over) {po.mean():.3f} hit {((po >= .5) == y).mean():.3f} "
                   f"Brier {np.mean((po - y) ** 2):.4f} LL {-np.mean(y * np.log(po) + (1 - y) * np.log(1 - po)):.4f}")
    if "fair_live" in rows[0]:
        a = np.array([x["act"] for x in rows])
        for nm, key in (("live", "fair_live"), ("cand", "fair_c")):
            f = np.array([x[key] for x in rows])
            msg.append(f"{nm} fair-line err {np.mean(a - f):+.2f} MAE {np.mean(np.abs(a - f)):.2f}")
    print(" | ".join(msg))


print(f"priced ATP BP plays: {len(out)}, joined {sum(1 for x in out if not x['missing'])}")
score(out, "ALL priced ATP BP (selection-free)")
score([x for x in out if not x.get("missing") and x["ev"] == 1], "  Challenger events")
score([x for x in out if not x.get("missing") and x["ev"] == 2], "  tour events")
print(f"\nposted BP picks joined to ATP: {sum(1 for x in posted if not x['missing'])} "
      f"(unjoined {sum(1 for x in posted if x['missing'])})")
score(posted, "ALL posted ATP BP")
score([x for x in posted if not x.get("missing") and x["ev"] == 1], "  Challenger events")
score([x for x in posted if not x.get("missing") and x["ev"] == 2], "  tour events")
okp = [x for x in posted if not x.get("missing")]
if okp:
    d = np.array([x["po_live"] - x["po_stored"] for x in okp if np.isfinite(x["po_stored"])])
    print(f"  live P(over) rebuilt vs stored: mean diff {d.mean():+.3f}, mean |diff| {np.abs(d).mean():.3f}")
    flips = [x for x in okp if (x["po_live"] >= .5) != (x["po_c"] >= .5)]
    print(f"  posted picks whose lean the candidate flips: {len(flips)}")
    for x in flips:
        print(f"    {x['day']} {x['who']} {x['lean']} {x['line']} act {x['act']:.0f} {x['res']}: "
              f"live {x['po_live']:.3f} -> cand {x['po_c']:.3f}")
pickle.dump({"priced": out, "posted": posted}, open("realline_bp_out.pkl", "wb"))

print("== BY MODEL VERSION (never pooled)")
for ver in sorted({x.get("ver") for x in out + posted if not x.get("missing")}, key=str):
    score([x for x in out if not x.get("missing") and x.get("ver") == ver], f"priced {ver}")
    score([x for x in posted if not x.get("missing") and x.get("ver") == ver], f"posted {ver}")
