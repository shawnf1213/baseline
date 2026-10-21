"""READ-ONLY. Replay the production Elo over the whole tennis_matches corpus in
chronological order and record, for every completed tour/Challenger singles
match, the WINNER's pre-match win probability (surface-blended, ratings BEFORE
the result) with both players' games. Seeds: the stored level seeds only (no
current-ranking look-ahead). Output: margin_rows.csv in this folder.

usage (backend env): python margin_replay.py
"""
import csv
import json
import os
import re
import sys
import time

sys.path.insert(0, r"E:\baseline\backend")
from sqlalchemy import create_engine, text  # noqa: E402
from src.elo import Ratings, win_prob, expected  # noqa: E402  (pure computation, no DB)
from src.elo import seeding as _seed  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "margin_rows.csv")
KEEP_CATS = {"ATP", "WTA", "Challenger", "WTA 125"}
SET_RE = re.compile(r"(\d+)-(\d+)")


def legal(a, b):
    w, l = max(a, b), min(a, b)
    return (w == 6 and l <= 4) or (w == 7 and l in (5, 6))


url = os.environ["DATABASE_PUBLIC_URL"]
if url.startswith("postgres://"):
    url = "postgresql://" + url[len("postgres://"):]
eng = create_engine(url)
t0 = time.time()
with eng.connect() as c:
    c.execute(text("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY"))
    row = c.execute(text("select value from cache_entries where cache_key = 'elo_meta'")).first()
    meta = json.loads(row[0]) if row else {}
    seeds = meta.get("seeding") or {}
    corpus_end = int(meta.get("last_ts") or time.time())
    print("seeding levels:", sorted((seeds.get("levels") or {}).keys()), "last_ts", corpus_end, flush=True)
    seed_fn = _seed.make_seed_fn(seeds, {}, corpus_end) if seeds else None
    r = Ratings(seed_fn=seed_fn)
    res = c.execution_options(stream_results=True).execute(text(
        "select event_id, start_timestamp, category, tour, surface, indoor, home_id, away_id, "
        "winner, status_code, score, round_name from tennis_matches "
        "where winner in (1, 2) order by start_timestamp, event_id"))
    n_all = n_out = 0
    with open(OUT, "w", newline="", encoding="utf8") as f:
        wr = csv.writer(f)
        wr.writerow(["event_id", "ts", "category", "tour", "surface", "indoor", "q", "q_overall",
                     "n_w", "n_l", "sets_w", "sets_l", "games_w", "games_l", "score_w"])
        for m in res:
            m = m._mapping
            w_id, l_id = (m["home_id"], m["away_id"]) if m["winner"] == 1 else (m["away_id"], m["home_id"])
            if m["status_code"] == 100 and m["category"] in KEEP_CATS and w_id in r.players and l_id in r.players:
                sets = [(int(a), int(b)) for a, b in SET_RE.findall(m["score"] or "")]
                if sets and all(legal(a, b) for a, b in sets):
                    if m["winner"] == 2:
                        sets = [(b, a) for a, b in sets]
                    sw = sum(1 for a, b in sets if a > b)
                    sl = len(sets) - sw
                    if sw in (2, 3) and sl < sw:
                        rw, rl = r.rating(w_id, m["surface"]), r.rating(l_id, m["surface"])
                        q = win_prob(rw, rl)
                        qo = expected(r.players[w_id]["overall"], r.players[l_id]["overall"])
                        wr.writerow([m["event_id"], m["start_timestamp"], m["category"], m["tour"],
                                     m["surface"], m["indoor"], round(q, 5) if q is not None else "",
                                     round(qo, 5), r.players[w_id]["n"], r.players[l_id]["n"], sw, sl,
                                     sum(a for a, b in sets), sum(b for a, b in sets),
                                     " ".join(f"{a}-{b}" for a, b in sets)])
                        n_out += 1
            r.update(w_id, l_id, m["surface"], int(m["start_timestamp"] or 0), None, None,
                     m["tour"], m["category"])
            n_all += 1
            if n_all % 50000 == 0:
                print(f"  {n_all} replayed, {n_out} recorded, {time.time() - t0:.0f}s", flush=True)
print(f"done: {n_all} replayed, {n_out} recorded -> {OUT} ({time.time() - t0:.0f}s)")
