"""The posted Break Points Won picks that logged production's own numbers
(model_inputs: bp_base_proj, bp_p_over, p_sel): production's chain against the
rebuilt break rates on the SAME picks — same shared win probability (the
logged p_sel, market included), same line, same mixture; only the matchup
break level differs. Selected plays (production chose them), so production's
own numbers are read on the plays its noise favoured — stated beside the result.
usage: python posted_check.py <stat_corpus.jsonl> <record_full.json>"""
import collections
import json
import math
import os
import pickle
import re
import sys
import unicodedata
from datetime import datetime

import numpy as np

sys.path.insert(0, r"E:\baseline\backend")
from src.calculations import props as PR  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
recs = pickle.load(open(os.path.join(HERE, "records_h365.pkl"), "rb"))
fo = pickle.load(open(os.path.join(HERE, "fit_out.pkl"), "rb"))
PRED = fo["PRED"]


def _norm(s):
    s = "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c))
    return re.sub(r"[^a-z ]", " ", s.lower()).strip()


def _key(name):
    parts = _norm(name).split()
    return (parts[-1] + " " + parts[0][0]) if len(parts) >= 2 else (parts[0] if parts else "")


names = {}
for line in open(sys.argv[1], encoding="utf-8"):
    r = json.loads(line)
    names[r["h"]] = r["hn"]
    names[r["a"]] = r["an"]
idx = collections.defaultdict(list)
for i, r in enumerate(recs):
    idx[(_key(names.get(r["ret"], "")), _key(names.get(r["srv"], "")))].append(i)

rows = []
for p in json.load(open(sys.argv[2], encoding="utf8")).get("picks") or []:
    if p.get("prop_type") != "Break Points Won" or p.get("result") not in ("W", "L"):
        continue
    mi = p.get("model_inputs")
    try:
        mi = json.loads(mi) if isinstance(mi, str) else (mi or {})
    except Exception:  # noqa: BLE001
        mi = {}
    if not isinstance(mi, dict) or not isinstance(mi.get("bp_p_over"), (int, float)):
        continue
    pday = datetime.strptime(p["generated_at"][:10], "%Y-%m-%d")
    best = None
    for i in idx.get((_key(p["player"]), _key(p["opponent"])), []):
        dd = abs((datetime.strptime(recs[i]["day"], "%Y-%m-%d") - pday).days)
        if dd <= 2 and (best is None or recs[i]["day"] >= recs[best]["day"]):
            best = i
    if best is None:
        continue
    r = recs[best]
    line = float(p["line"])
    p_sel = mi.get("p_sel")
    p_sel = (p_sel / 100.0 if p_sel > 1 else p_sel) if isinstance(p_sel, (int, float)) else None
    if p_sel is None:
        continue
    fmt = "best_of_5" if r["bo5"] else "best_of_3"
    base_pop = PR._BP_BASE_POP_BO5 if r["bo5"] else PR._BP_BASE_POP[r["tour"]]
    row = {"ver": p.get("model_version"), "lean": p["lean"], "line": line, "B": r["B"], "won": p["result"] == "W",
           "po_prod": float(mi["bp_p_over"]), "base_prod": mi.get("bp_base_proj"), "tour": r["tour"],
           "lv": (r["lv_r"], r["lv_s"], r["lv_ev"]), "player": p["player"], "opp": p["opponent"]}
    for k in PRED:
        base = base_pop * PRED[k][best] / r["mu_tourlvl"]
        row[f"po_{k}"] = PR.bp_scenario_mixture(p_sel, line, base, r["tour"], fmt)["p_over"]
        row[f"base_{k}"] = base
    rows.append(row)
print("posted BP picks matched to the corpus with logged production numbers:", len(rows),
      collections.Counter(r["ver"] for r in rows).most_common())


def score(rs, label):
    y = np.array([r["B"] > r["line"] for r in rs], float)
    side_over = np.array([r["lean"] == "OVER" for r in rs])
    won = np.array([r["won"] for r in rs], float)
    out = [f"{label}: n {len(rs)} | posted hit {won.mean():.3f}"]
    for k in ("prod", "naive", "joint", "level"):
        po = np.array([r[f"po_{k}"] for r in rs])
        ps = np.where(side_over, po, 1 - po)                       # P(posted side)
        b = np.mean((po - y) ** 2)
        pc = np.clip(po, 1e-3, 1 - 1e-3)
        ll = -np.mean(y * np.log(pc) + (1 - y) * np.log(1 - pc))
        keep = (ps >= 0.5)
        out.append(f"{k}: Brier {b:.4f} LL {ll:.4f} mean P(side) {ps.mean():.3f} | keeps the side on "
                   f"{keep.mean():.0%} (hit {won[keep].mean() if keep.any() else float('nan'):.3f}), flips "
                   f"{(~keep).sum()} (posted side won {won[~keep].mean() if (~keep).any() else float('nan'):.3f})")
    print("\n  ".join(out))


score(rows, "ALL")
for ver in sorted({r["ver"] for r in rows}):
    rs = [r for r in rows if r["ver"] == ver]
    if len(rs) >= 15:
        score(rs, f"model {ver}")
base_prod = np.array([r["base_prod"] for r in rows if isinstance(r["base_prod"], (int, float))])
base_j = np.array([r["base_joint"] for r in rows if isinstance(r["base_prod"], (int, float))])
print(f"\nmatchup break level: production base mean {base_prod.mean():.2f} vs joint {base_j.mean():.2f}; "
      f"corr {np.corrcoef(base_prod, base_j)[0, 1]:.2f}")
for r in rows:
    if "Duckworth" in r["player"]:
        print("Duckworth:", {k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()})


def _maj(c, ev):
    return max((2, 1, 0), key=lambda k: (c[k], k)) if sum(c) else int(ev)


cross = [r for r in rows if _maj(r["lv"][0], r["lv"][2]) != _maj(r["lv"][1], r["lv"][2])]
same = [r for r in rows if _maj(r["lv"][0], r["lv"][2]) == _maj(r["lv"][1], r["lv"][2])]
score(cross, "CROSS-LEVEL (returner and server at different majority levels)")
score(same, "SAME LEVEL")
for t in ("ATP", "WTA"):
    score([r for r in rows if r["tour"] == t], t)
