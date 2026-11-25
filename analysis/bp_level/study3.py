"""Challenger study, step 3 — the posted record by prop at Challenger level,
and the stats coverage behind the players we price (how many of a player's
recent matches have statistics cached — the projections' raw material)."""
import collections
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
js = json.load(open(os.path.join(HERE, "record.json"), encoding="utf-8"))
picks = [dict(p, book="prizepicks") for p in js.get("picks") or []]
picks += [dict(p, book="underdog") for p in ((js.get("underdog") or {}).get("picks") or [])]


def lvl(p):
    pr, orr = p.get("player_rank"), p.get("opponent_rank")
    if pr is None or orr is None:
        return None
    lo, hi = min(pr, orr), max(pr, orr)
    return "chall" if lo > 100 else ("tour" if hi <= 100 else "mixed")


by = collections.defaultdict(lambda: [0, 0])
for p in picks:
    if p.get("excluded_from_record"):
        continue
    res = str(p.get("result") or "").upper()[:1]
    lv = lvl(p)
    if res not in ("W", "L") or lv is None:
        continue
    by[(lv, p.get("prop_type"))][0 if res == "W" else 1] += 1
print("posted record since 9/25 by level x prop:")
for lv in ("chall", "mixed", "tour"):
    for (l2, prop), (w, l) in sorted(by.items()):
        if l2 == lv:
            print(f"  {lv:6} {prop:24} {w}-{l}  {100 * w / max(1, w + l):.1f}%")

# stats coverage: corpus matches WITH cached statistics are only in the stats export;
# here: how many of each Challenger-board player's last-365-day matches are ITF vs
# Challenger vs tour (ITF matches rarely carry Sofascore statistics)
corpus = json.load(open(os.path.join(HERE, "corpus.json"), encoding="utf-8"))
plays = [r for r in json.load(open(os.path.join(HERE, "priced_plays.json"), encoding="utf-8"))
         if r.get("status") == "graded" and r.get("start_ts")]
LEV = {"ATP": "tour", "WTA": "tour", "Challenger": "chall", "WTA 125": "chall", "ITF Men": "itf", "ITF Women": "itf"}
cat_of = {m["e"]: LEV.get(m.get("cat")) for m in corpus}
mix = collections.defaultdict(collections.Counter)
for m in corpus:
    lv = LEV.get(m.get("cat"))
    for pid in (m.get("h"), m.get("a")):
        if pid is not None and lv:
            mix[str(pid)][lv] += 1
chall_players = {str(p["player_id"]) for p in plays if cat_of.get(p["event_id"]) == "chall"}
tour_players = {str(p["player_id"]) for p in plays if cat_of.get(p["event_id"]) == "tour"}
for name, ps in (("Challenger-board players", chall_players), ("tour-board players", tour_players)):
    tot = collections.Counter()
    for pid in ps:
        tot.update(mix.get(pid) or {})
    n = sum(tot.values())
    print(f"\n{name}: {len(ps)} players; their corpus matches since 10/2025: {n} — "
          + ", ".join(f"{k} {100 * v / max(1, n):.0f}%" for k, v in tot.most_common()))
