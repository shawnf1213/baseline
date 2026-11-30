"""Offline checks on the fresh rows.json before the backtest (no network).

1. Can the qualify gates be recomputed? (p_side / confidence parts; edge_sd is not a row field)
2. Coin flips among qualified star-eligible rows (|ref projection - line| < KNIFE_EDGE).
3. p_push recoverable? (UNDER: 1 - p_over - p_side; half lines: 0; OVER on whole lines: unknown)
4. 2026.11.03-calibrated pending rows: is `confidence` the calibrated chance, and with which k?
5. Ties on framework confidence at the top of each pool.
"""
import collections as C
import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
d = json.load(open(os.path.join(HERE, "rows.json"), encoding="utf-8"))
rows = d["rows"]
cal = json.load(open(os.path.join(HERE, "calibration.json"), encoding="utf-8"))
COMBO = ("pra", "pr", "pa", "ra")
KNIFE = {"fg3m": 0.5, "pts": 2.0, "reb": 1.0, "ast": 1.0, "nba_fantasy_pts": 3.0,
         "pra": 3.0, "pr": 2.5, "pa": 2.5, "ra": 1.5}
EARLY = ("2026.10.16-early-season", "2026.10.21-points-by-shot")

q = [r for r in rows if r.get("qualified") and r.get("model_version") != "2026.11.03-calibrated"]
bad = C.Counter()
for r in q:
    combo = r["prop"] in COMBO
    if r["p_side"] < (0.56 if combo else 0.52):
        bad["p_side below bar"] += 1
    if r["confidence"] < (68 if combo else 60):
        bad["conf below bar"] += 1
print("qualified rows (scored versions):", len(q), "gate violations:", dict(bad) or "none")
# rows that pass p/conf parts but are not qualified (edge_sd or prior-season gate)
nq = [r for r in rows if not r.get("qualified") and r.get("model_version") != "2026.11.03-calibrated"]
pp = sum(1 for r in nq if r["p_side"] >= (0.56 if r["prop"] in COMBO else 0.52)
         and r["confidence"] >= (68 if r["prop"] in COMBO else 60))
print("not-qualified rows that clear the p/conf parts (so edge_sd / prior-season decided):", pp, "of", len(nq))

# coin flips
cf = C.Counter()
for r in q:
    if r["prop"] not in ("pts", "reb", "ast", "fg3m"):
        continue
    ref = r.get("projection_mean") if r["model_version"] in EARLY else r.get("projection")
    if not isinstance(ref, (int, float)):
        ref = r.get("projection")
    cf[(r["model_version"], abs(ref - r["line"]) < KNIFE[r["prop"]])] += 1
print("star-eligible qualified rows by (version, coin_flip):", sorted(cf.items()))

# p_push
pc = C.Counter()
for r in rows:
    whole = float(r["line"]) == int(r["line"])
    if not whole:
        pc["half line (p_push=0)"] += 1
    elif r["lean"] == "UNDER":
        pc["whole UNDER (derivable)"] += 1
    else:
        pc["whole OVER (unknown)"] += 1
print("p_push availability (all rows):", dict(pc))
pcq = C.Counter()
for r in q:
    whole = float(r["line"]) == int(r["line"])
    pcq["half" if not whole else ("whole UNDER" if r["lean"] == "UNDER" else "whole OVER")] += 1
print("p_push availability (qualified):", dict(pcq))
pushes = [1 - r["p_over"] - r["p_side"] for r in rows if r["lean"] == "UNDER" and float(r["line"]) == int(r["line"])]
print("derived p_push on whole UNDER lines: mean %.4f min %.4f max %.4f" % (
    sum(pushes) / len(pushes), min(pushes), max(pushes)))


def sig(z):
    return 1 / (1 + math.exp(-z)) if z >= 0 else math.exp(z) / (1 + math.exp(z))


def logit(p):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


new = [r for r in rows if r["model_version"] == "2026.11.03-calibrated"]
print("11.03 rows:", len(new), "status", C.Counter(r["status"] for r in new),
      "qualified", sum(1 for r in new if r["qualified"]))
print("11.03 confidence values:", sorted(C.Counter(r["confidence"] for r in new).items()))
for k in (0.2037, 0.149, 0.36, 0.0429, 0.0905):
    ok = tot = 0
    for r in new:
        whole = float(r["line"]) == int(r["line"])
        if whole and r["lean"] == "OVER":
            continue
        ppush = (1 - r["p_over"] - r["p_side"]) if (whole and r["lean"] == "UNDER") else 0.0
        p = r["p_side"] / (1 - ppush) if ppush < 0.999 else r["p_side"]
        c = int(round(100 * sig(k * logit(p))))
        tot += 1
        ok += (c == r["confidence"])
    print(f"  k={k}: recorded confidence == round(100*calibrated_p) on {ok}/{tot} rows with known p_push")

# ties at the top of each qualified pool (framework confidence), scored versions
pools = C.defaultdict(list)
for r in q:
    if r["status"] in ("graded", "void"):
        pools[(r["model_version"], r["book"], r["slate_date"])].append(r)
tie = sum(1 for P in pools.values() if len(P) > 1 and
          sorted((x["confidence"] for x in P), reverse=True)[0] == sorted((x["confidence"] for x in P), reverse=True)[1])
print("pools:", len(pools), "with a tie for the top framework confidence:", tie)
pst = C.Counter()
for P in pools.values():
    s = sorted((x["p_side"] for x in P), reverse=True)
    pst["p_side tie at top" if len(s) > 1 and s[0] == s[1] else "no p_side tie"] += 1
print(dict(pst))
print("void rows actual:", C.Counter(str(r.get("actual")) for r in rows if r["status"] == "void"))
print("graded rows with non-numeric actual:", sum(1 for r in rows if r["status"] == "graded" and not isinstance(r.get("actual"), (int, float))))
print("projection_mean missing on graded:", sum(1 for r in rows if r["status"] == "graded" and not isinstance(r.get("projection_mean"), (int, float))))
print("tipoff examples:", [r["tipoff"] for r in q[:3]])
print("team/opponent missing on qualified:", sum(1 for r in q if not r.get("team") or not r.get("opponent")))
