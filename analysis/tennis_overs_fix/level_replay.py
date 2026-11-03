"""Walk-forward replay of PRODUCTION's ATP break level (src/bp_points: the
Replay accumulators + matchup() formula, imported, not copied) over the stat
corpus, so every ATP tour-level best-of-three match gets the exact level the
live mixture would have been handed before it was played. Writes
atp_level_records.pkl beside this file (gitignored) with, per returner side:
day, court type, scenario (S1..S4), breaks, the live level (base / 2.01) and
the returner / server factors.

usage: python atp_level_replay.py <stat_corpus.jsonl>
"""
import json
import os
import pickle
import re
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "backend"))
from src import bp_points as BPP  # noqa: E402
from src.calculations import props as P  # noqa: E402

SET_RE = re.compile(r"(\d+)-(\d+)")
GS = ("australian open", "roland garros", "french open", "wimbledon", "us open")
LV = BPP.LV
TOUR = sys.argv[2] if len(sys.argv) > 2 else "ATP"
BPP.TOURS = (TOUR,)


class _View(dict):
    """The package's "pid|level" string keys read straight off the replay's
    (pid, level) tuple keys, so matchup() runs on the live state without
    re-encoding it per match."""

    def __init__(self, d, cast):
        super().__init__()
        self.d, self.cast = d, cast

    def get(self, k, default=None):
        a, b = k.rsplit("|", 1) if "|" in k else (k, "")
        return self.d.get((self.cast(a), b), default)

    def __bool__(self):          # matchup() reads `pk.get(side) or {}`
        return True


def main():
    t0 = time.time()
    rows = []
    for line in open(sys.argv[1], encoding="utf-8"):
        r = json.loads(line)
        if r.get("sc") != 100 or r.get("tour") != TOUR or r.get("w") not in (1, 2):
            continue
        rows.append(r)
    rows.sort(key=lambda r: (r["ts"], r["e"]))
    print(f"{TOUR} matches {len(rows)} loaded {time.time() - t0:.0f}s", flush=True)
    rp = BPP.Replay()
    pk = {"JR": _View(rp.JR, int), "JS": _View(rp.JS, int), "POP": _View(rp.POP, str), "built_at": 0}
    BPP._state["pkg"] = pk
    out = []
    for x in rows:
        ts = x["ts"]
        lv = LV.get(x.get("cat") or TOUR, 2)
        tname = (x.get("t") or "").lower()
        sets = [(int(a), int(b)) for a, b in SET_RE.findall(x.get("score") or "")]
        bo5 = len(sets) >= 4 or (any(g in tname for g in GS) and "qualif" not in tname
                                 and "qualif" not in (x.get("rnd") or "").lower())
        st = x.get("st") or {}
        if lv == 2 and not bo5 and len(sets) in (2, 3) and st:
            for si in (0, 1):
                R, S = (x["h"], x["a"]) if si == 0 else (x["a"], x["h"])
                so = 1 - si
                v = st.get("break points saved")
                if not v or v[2 * so] is None or v[2 * so + 1] is None:
                    continue
                B = v[2 * so + 1] - v[2 * so]
                m = BPP.matchup(R, S, x.get("surf"), TOUR, indoor=bool(x.get("ind")), best_of_5=False, now=ts)
                won = (x["w"] == 1) == (si == 0)
                scen = ("S1" if len(sets) == 2 else "S2") if won else ("S4" if len(sets) == 2 else "S3")
                out.append({"ts": ts, "day": x.get("day"), "surf": x.get("surf"), "ind": 1 if x.get("ind") else 0,
                            "scen": scen, "B": float(B), "R": R, "S": S, "e": x["e"],
                            "level": (m["base"] / P._BP_BASE_POP[TOUR]) if m else None,
                            "fr": m["returner_factor"] if m else None, "fs": m["server_factor"] if m else None,
                            "nr": m["returner_games"] if m else None, "ns": m["server_games"] if m else None})
        rp.update(x)
    print(f"records {len(out)} with level {sum(1 for o in out if o['level'] is not None)} in {time.time() - t0:.0f}s")
    pickle.dump(out, open(os.path.join(HERE, f"{TOUR.lower()}_level_records.pkl"), "wb"))


if __name__ == "__main__":
    main()
