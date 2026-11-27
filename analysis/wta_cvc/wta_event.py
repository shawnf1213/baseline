"""Between-event variation at WTA 125 events, and whether an event's EARLIER matches predict its later ones."""
import pickle, math, collections
import numpy as np
exec(open("wta_corpus1.py", encoding="utf-8").read().split("wta = [")[0])   # W, factor, rate, lvl
recs = pickle.load(open("records_h365_1127.pkl", "rb"))
wta = [r for r in recs if r["tour"] == "WTA" and not r["bo5"]]
print("ITF Women days:", min((r["day"] for r in wta if r["cat"] == "ITF Women"), default=None), max((r["day"] for r in wta if r["cat"] == "ITF Women"), default=None))
for r in wta:
    r["_rate"] = rate(r)
ok = [r for r in wta if r["_rate"] is not None and r["day"] >= "2025-01-01"]
def ev_key(r):
    # an event = tournament name within a 10-day block of its first match
    return (r["cat"], r.get("t"), r["surf"])
evs = collections.defaultdict(list)
for r in ok:
    evs[ev_key(r)].append(r)
# split same-named events in different weeks
events = []
for k, rs in evs.items():
    rs.sort(key=lambda r: r["ts"])
    cur = [rs[0]]
    for r in rs[1:]:
        if r["ts"] - cur[-1]["ts"] > 6 * 86400:
            events.append((k, cur)); cur = [r]
        else:
            cur.append(r)
    events.append((k, cur))
print("events:", collections.Counter(k[0] for k, _ in events))
for cat in ("WTA 125", "WTA"):
    E = [(k, rs) for k, rs in events if k[0] == cat and len(rs) >= 20]
    ratios = np.array([sum(r["B"] for r in rs) / sum(r["_rate"] * r["RG"] for r in rs) for _, rs in E])
    preds = np.array([sum(r["_rate"] * r["RG"] for r in rs) for _, rs in E])
    # Poisson-only sd of a ratio = 1/sqrt(pred); breaks are under-dispersed per game (binomial), so this is an upper bound on noise
    noise_var = np.mean(1.0 / preds)
    print(f"{cat}: events {len(E)}  ratio mean {ratios.mean():.3f} sd {ratios.std():.3f}  (sampling sd ~{math.sqrt(noise_var):.3f})"
          f"  -> between-event sd ~{math.sqrt(max(0.0, ratios.var() - noise_var)):.3f}")
    for (k, rs), q in sorted(zip(E, ratios), key=lambda z: z[0][1][0]["ts"])[-14:]:
        print(f"    {rs[0]['day']} {str(k[1])[:28]:28} {k[2]:5} n={len(rs):3} ratio {q:.3f}  breaks/match {np.mean([r['B'] for r in rs]):.2f}")
