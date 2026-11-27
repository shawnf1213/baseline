"""This week's Buenos Aires WTA 125 Break Points lines: live (stored) v the opponent-adjusted
rate from the end-of-corpus replay state, same solved win probability, same line."""
import json, math, pickle, sys, bisect, collections
import numpy as np
sys.path.insert(0, r"E:\baseline\backend")
from src.calculations import props as PR  # noqa: E402
exec(open("realline_wta2.py", encoding="utf-8").read().split("rows = []")[0].split("recs = pickle.load")[0])
src = open("realline_wta2.py", encoding="utf-8").read()
exec(src[src.index("LVR = {"):src.index("def is_cvc")])          # RH, rlevel
exec(src[src.index("def elastic"):src.index("rows = []")])        # elastic, median, solve_p
st = pickle.load(open("records_h365_1127_state.pkl", "rb"))
JR, JS, POP, END = st["JR"], st["JS"], st["POP"], st["end"]
W = (-0.6087466, 1.0235034, 1.0733207, 0.5684477, 0.2195588)
LAM = math.log(2) / (365 * 86400.0)
def rd(d, k, now):
    v = d.get(k)
    if v is None: return [0.0, 0.0, 0.0]
    f = math.exp(-LAM * max(0.0, now - v[-1])); return [x * f for x in v[:-1]]
def fac(d, pid, surf, now):
    bA, eA, nA = rd(d, (pid, "All"), now); bS, eS, _ = rd(d, (pid, surf), now)
    fA = (bA + 30) / (eA + 30); return (bS + 300 * fA) / (eS + 300), nA
def mu(k):
    p = POP.get(("WTA", k)); return p[0] / p[1]
pp = json.load(open("priced_plays.json", encoding="utf-8"))
print(f"{'player':28} {'line':>4} {'side':5} conf | {'live P':>6} {'adj P':>6} | levels  | live mean / adj mean | result")
for p in sorted(pp, key=lambda p: (p.get("start_ts") or 0, p.get("player"))):
    if p.get("prop_type") != "Break Points Won" or "Buenos Aires" not in str(p.get("court")) or (p.get("start_ts") or 0) < 1795300000:
        continue
    R, S, now = int(p["player_id"]), int(p["opponent_id"]), float(p["start_ts"])
    fr, nr = fac(JR, R, "Clay", now); fs, ns = fac(JS, S, "Clay", now)
    lr, ls = rlevel(R, now), rlevel(S, now)
    cvc = lr is not None and ls is not None and lr < 1.5 and ls < 1.5
    line = float(p["line"])
    if nr <= 0 or ns <= 0:
        print(f"{p['player'][:28]:28} no statistics for a side"); continue
    rate = math.exp(W[0] + W[1] * math.log(max(fr, .05)) + W[2] * math.log(max(fs, .05)) + W[3] * math.log(mu("Clay")) + W[4])
    base = PR._BP_BASE_POP["WTA"] * rate / mu("lvl2")
    sol = solve_p(float(p["p_over"]), float(p["final"]), line)
    if sol is None:
        print(f"{p['player'][:28]:28} (no solve)"); continue
    _, ps, chain_base = sol
    po_l, mm_l = elastic(ps, line, chain_base); po_a, mm_a = elastic(ps, line, base)
    res = p.get("actual")
    side_now = "OVER" if po_a >= 0.5 else "UNDER"
    print(f"{p['player'][:28]:28} {line:4.1f} {str(p.get('side')):5} {p.get('posted_conf') or '':>4} | {float(p['p_over']):6.3f} {po_a:6.3f} | "
          f"{(lr or 0):.2f}/{(ls or 0):.2f}{' CvC' if cvc else ' mix'} | {mm_l:4.2f} / {mm_a:4.2f} (p {ps:.2f}) | {res if res is not None else p.get('status')} -> adj leans {side_now}")
