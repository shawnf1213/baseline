"""READ-ONLY: does tg_market.sharp_read match today's PrizePicks Total Games
plays to the sharp books' tennis totals? The live tennis games board (GET
/api/books/games?sport=tennis) and the pending TG priced plays (pp: store via
the Postgres public URL). Counts and a few names only."""
import json
import os
import sys
import time

import psycopg2
import requests

sys.path.insert(0, r"E:\baseline\backend")
from src import tg_market as T  # noqa: E402

js = requests.get("https://backend-production-84ab.up.railway.app/api/books/games", params={"sport": "tennis"},
                  timeout=150).json()
games = js.get("games") or []
tot = [g for g in games if (g.get("markets") or {}).get("total")]
print(f"tennis games on the board: {len(games)}, with a total: {len(tot)}; books: "
      f"{sorted({b for g in tot for b in (g['markets']['total'].get('books') or {})})}")
con = psycopg2.connect(os.getenv("DATABASE_PUBLIC_URL"))
con.set_session(readonly=True, autocommit=True)
cur = con.cursor()
cur.execute("select value from cache_entries where cache_key like 'pp:%%'")
now = time.time()
pend = []
for (v,) in cur.fetchall():
    r = v if isinstance(v, dict) else json.loads(v)
    if r.get("prop_type") == "Total Games" and r.get("status") == "pending" and (r.get("start_ts") or 0) > now - 3600:
        pend.append(r)
print("pending TG priced plays (upcoming):", len(pend))
hit = 0
for r in pend:
    rd = T.sharp_read(r.get("player"), r.get("opponent"), r.get("line"), games)
    if rd:
        hit += 1
        if hit <= 6:
            print(f"  {r.get('player')} v {r.get('opponent')}: PP {r.get('line')} | sharp {rd['sharp_line']} "
                  f"P(over sharp) {rd['p_over_sharp_line']} -> P(over PP) {rd['p_over_pp_line']} (books {rd['books']}) "
                  f"| model {r.get('final')}")
print(f"matched {hit} of {len(pend)}")
if pend and not hit and tot:
    print("sample board names:", [(g['home'], g['away']) for g in tot[:5]])
    print("sample PP names:", [(r.get('player'), r.get('opponent')) for r in pend[:5]])
