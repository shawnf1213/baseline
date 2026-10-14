"""Build or extend the tennis results corpus and replay our own Elo.

    railway run -p <backend project> -s <backend service> -e production -- \
        python scripts/elo_backfill.py --days 730 --pace 2.5
    python scripts/elo_backfill.py --rebuild            # replay only (incremental)
    python scripts/elo_backfill.py --rebuild --full     # replay from 1500 for everyone
    python scripts/elo_backfill.py --stats              # corpus + rating counts

Runs under `railway run` so DATABASE_URL and the proxy credentials come from
the service environment. Resumable: days already fetched are skipped. Paced:
one request every ~2.5 s with jitter, never a burst (operator rule).
"""
import argparse
import logging
import os
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "backend"))
os.chdir(os.path.join(HERE, "..", "backend"))

logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s | %(message)s")
logging.getLogger("baseline.elo").setLevel(logging.INFO)
logging.getLogger("baseline.elo.corpus").setLevel(logging.INFO)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=0, help="calendar days back from yesterday to fetch")
    ap.add_argument("--pace", type=float, default=2.5)
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--top", type=str, default="", help="print top-20 for a tour, e.g. ATP or WTA:clay")
    a = ap.parse_args()

    from src import database
    database.init_db()
    from src.elo import corpus

    if a.days:
        days = corpus.days_back(a.days)
        print(f"backfill: {len(days)} days x {len(corpus.CATEGORIES)} categories, pace {a.pace}s")
        t0 = time.time()
        out = corpus.backfill(days, pace_s=a.pace)
        print("backfill:", out, f"({(time.time() - t0) / 60:.1f} min)")
    if a.rebuild or a.days:
        t0 = time.time()
        out = corpus.rebuild(full=a.full)
        print("rebuild:", out, f"({time.time() - t0:.0f}s)")
    if a.stats or a.days or a.rebuild:
        print("corpus:", database.tennis_matches_stats())
        print("elo meta:", database.cache_get(corpus._META_KEY))
    if a.top:
        tour, _, surf = a.top.partition(":")
        rows = database.tennis_elo_top(tour.upper(), surf or None, limit=20)
        print(f"top 20 {tour.upper()} {surf or 'overall'}:")
        for i, r in enumerate(rows, 1):
            print(f"  {i:2d}. {r['name']:28s} overall {r['overall']:7.1f}  hard {r['hard']:7.1f}  "
                  f"clay {r['clay']:7.1f}  grass {r['grass']:7.1f}  n {r['n']}")


if __name__ == "__main__":
    main()
