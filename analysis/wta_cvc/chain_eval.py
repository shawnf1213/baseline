"""(1) Fidelity: the replayed chain against the live inputs stored on posted WTA BP picks.
(2) Level bias of the live chain v the opponent-adjusted rate, by cell, through the
    production WTA elastic mixture (Elo win probability, walk-forward).
(3) Proxy-line scoring (trailing-10 line) for 2026, by cell, with the rolling
    Challenger-v-Challenger calibration of the opponent-adjusted rate (60 days, K 200)."""
import bisect
import collections
import datetime as dt
import json
import math
import pickle
import sys
import unicodedata

import numpy as np

sys.path.insert(0, r"E:\baseline\backend")
from src.calculations import props as PR  # noqa: E402

ch = pickle.load(open("chain_records.pkl", "rb"))
recs = pickle.load(open("records_h365_1127.pkl", "rb"))
J = {(r["e"], r["ret"]): r for r in recs if r["tour"] == "WTA"}
W = (-0.6087466, 1.0235034, 1.0733207, 0.5684477, 0.2195588)
K1, K2, K3 = 30.0, 300.0, 300.0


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
                    + W[3] * math.log(r["mu"][k]) + W[4] * 1.0)


def elastic(p, line, base):
    p = max(0.02, min(0.98, p))
    p3w, p3l = PR._scenario_p3(p, PR._PTGW_SCEN_FIT["WTA"], tour="WTA")
    pr = {"S1": p * (1 - p3w), "S2": p * p3w, "S3": (1 - p) * p3l, "S4": (1 - p) * (1 - p3l)}
    scale = max(PR._BP_SCALE_LO, min(PR._BP_SCALE_HI, base / PR._BP_BASE_POP["WTA"]))
    z = max(-PR._BP_ELASTIC_Z, min(PR._BP_ELASTIC_Z, math.log(p / (1 - p))))
    po = mm = 0.0
    for s in ("S1", "S2", "S3", "S4"):
        A, G, H, PHI = PR._BP_ELASTIC["WTA"][s]
        mu = A * scale ** G * math.exp(H * z)
        if line is not None:
            po += pr[s] * PR._count_sf(line, mu, math.sqrt(PHI * mu))
        mm += pr[s] * mu
    return po, mm


rows = []
for c in ch:
    r = J.get((c["e"], c["ret"]))
    if r is None:
        continue
    rt = rate(r)
    if rt is None:
        continue
    lr, ls = c["lr"], c["ls"]
    cell = ("cvc" if (lr is not None and ls is not None and lr < 1.5 and ls < 1.5) else
            "tvt" if (lr is not None and ls is not None and lr >= 1.5 and ls >= 1.5) else "mix")
    c.update(rate=rt, jbase=PR._BP_BASE_POP["WTA"] * rt / r["mu_tourlvl"], cell=cell, line=r["line"],
             d=int(c["ts"] // 86400), month=c["day"][:7])
    rows.append(c)
print("joined", len(rows), collections.Counter(x["cell"] for x in rows))

# ── (1) fidelity against posted picks ──
names = {}
for line in open("stat_corpus_1127.jsonl", encoding="utf-8"):
    x = json.loads(line)
    if x.get("tour") == "WTA":
        names[x["h"]] = x.get("hn")
        names[x["a"]] = x.get("an")


def norm(s):
    return "".join(ch_ for ch_ in unicodedata.normalize("NFKD", str(s or "")).lower() if ch_.isalpha())


by_name = collections.defaultdict(list)
for c in rows:
    by_name[norm(names.get(c["ret"]))].append(c)
js = json.load(open("record.json", encoding="utf-8"))
fid = []
for q in js.get("picks") or []:
    if q.get("prop_type") != "Break Points Won":
        continue
    mi = q.get("model_inputs") or {}
    if isinstance(mi, str):
        try:
            mi = json.loads(mi)
        except Exception:  # noqa: BLE001
            continue
    if mi.get("bp_base_proj") is None or mi.get("c1_opp_faced") is None:
        continue
    t0 = dt.datetime.fromisoformat(str(q["generated_at"])[:19]).timestamp()
    cands = [c for c in by_name.get(norm(q.get("player")), []) if abs(c["ts"] - t0) < 2.5 * 86400]
    opp = norm(q.get("opponent"))
    cands = [c for c in cands if norm(names.get(c["srv"])) == opp] or cands
    if not cands:
        continue
    c = min(cands, key=lambda c: abs(c["ts"] - t0))
    fid.append((q, mi, c))
print(f"\n(1) FIDELITY: {len(fid)} posted WTA BP picks matched to the replay")
if fid:
    st = np.array([float(mi["bp_base_proj"]) for q, mi, c in fid])
    rp = np.array([c["base"] for q, mi, c in fid])
    jb = np.array([c["jbase"] for q, mi, c in fid])
    c1s = np.array([float(mi["c1_opp_faced"]) for q, mi, c in fid])
    c1r = np.array([c["c1"] for q, mi, c in fid])
    cvs = np.array([float(mi.get("c3_conv_pct") or np.nan) for q, mi, c in fid])
    cvr = np.array([c["conv"] for q, mi, c in fid])
    print(f"  live stored base mean {st.mean():.2f} | replayed chain {rp.mean():.2f} (corr {np.corrcoef(st, rp)[0, 1]:.2f}, "
          f"median ratio {np.median(rp / st):.3f}) | opponent-adjusted {jb.mean():.2f} (corr {np.corrcoef(st, jb)[0, 1]:.2f})")
    print(f"  C1 stored {c1s.mean():.2f} v replay {c1r.mean():.2f} (corr {np.corrcoef(c1s, c1r)[0, 1]:.2f}); "
          f"conversion stored {np.nanmean(cvs):.1f} v replay {cvr.mean():.1f} (corr {np.corrcoef(np.nan_to_num(cvs, nan=45), cvr)[0, 1]:.2f})")
    for q, mi, c in sorted(fid, key=lambda z: str(z[0]["generated_at"]))[-10:]:
        print(f"   {str(q['generated_at'])[:10]} {q['player'][:20]:20} cell {c['cell']:3} stored base {float(mi['bp_base_proj']):.2f} "
              f"replay {c['base']:.2f} joint {c['jbase']:.2f} | C1 {float(mi['c1_opp_faced']):.1f}/{c['c1']:.1f} "
              f"conv {mi.get('c3_conv_pct')}/{c['conv']:.1f} | actual {c['B']:.0f}")

# ── (2) level bias through the mixture ──
for c in rows:
    c["mm_chain"] = elastic(c["p"], None, c["base"])[1]
    c["mm_joint"] = elastic(c["p"], None, c["jbase"])[1]
print("\n(2) actual breaks / mixture mean (Elo p), 2025-07..2026-11")


def bias(sel, label):
    if not sel:
        return
    B = sum(x["B"] for x in sel)
    print(f"  {label:34} n={len(sel):6} actual {B / len(sel):.2f} | live chain {sum(x['mm_chain'] for x in sel) / len(sel):.2f} "
          f"(ratio {B / sum(x['mm_chain'] for x in sel):.3f}) | opp-adjusted {sum(x['mm_joint'] for x in sel) / len(sel):.2f} "
          f"(ratio {B / sum(x['mm_joint'] for x in sel):.3f})")


for cell in ("tvt", "mix", "cvc"):
    bias([x for x in rows if x["cell"] == cell], f"{cell}")
    for cat in ("WTA", "WTA 125"):
        bias([x for x in rows if x["cell"] == cell and x["cat"] == cat], f"   {cell} at {cat} events")
for cat in ("WTA", "WTA 125"):
    for s in ("Clay", "Hard", "Grass"):
        bias([x for x in rows if x["cat"] == cat and x["surf"] == s], f"{cat} {s}")
print("  C-v-C by returner's chances-created factor (fwd) and server-half factor:")
for lo, hi in ((0, 1.0), (1.0, 1.15), (1.15, 1.25), (1.25, 9)):
    bias([x for x in rows if x["cell"] == "cvc" and lo <= x["srv_f"] < hi], f"   C-v-C srv_f {lo:.2f}-{hi:.2f}")
pickle.dump(rows, open("eval_rows.pkl", "wb"))
