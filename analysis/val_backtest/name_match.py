"""
Sanity pass: today's real Valorant lines (Underdog, through the books layer)
resolved against the local bo3 store with the model's own join
(esports/val/lines.py: schema.player_key, the group_key leet fold, team, then
activity). Read-only: one Underdog board read, no writes anywhere.

    cd backend
    py -3 ../analysis/val_backtest/name_match.py --db esports/val/_data/val.sqlite --out ../analysis/val_backtest/name_match.json
"""
import argparse
import datetime as _dt
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "backend"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    from esports.val import lines, service, store
    from src.books import underdog
    from src.books.schema import group_key, player_key
    url = a.db if a.db.startswith("sqlite") else "sqlite:///" + os.path.abspath(a.db).replace("\\", "/")
    if store.init(url) is None:
        print("no store")
        return 2
    offers = [o.as_dict() for o in underdog.fetch("val")]
    now = _dt.datetime.now(_dt.timezone.utc)
    ctx = service.build_context(store.all_player_maps(), store.rows("maps"), store.rows("matches"), store.teams(),
                                store.players(), now)
    seen = {}
    for o in offers:
        k = group_key("val", player_key(o["player"]))
        seen.setdefault(k, o)
    out = {"generated": now.isoformat(timespec="seconds"), "offers": len(offers),
           "markets": sorted({o["market"] for o in offers}), "players": len(seen), "rows": []}
    for k, o in sorted(seen.items(), key=lambda kv: (kv[1].get("team") or "", kv[0])):
        pl = lines.resolve(o["player"], o.get("team"), ctx["index"], ctx["teams"], now_iso=ctx["now"])
        rows = ctx["by_player"].get(pl["id"]) if pl else None
        opp = lines.team_id_for(o.get("opponent"), ctx["teams"], ctx.get("active")) if o.get("opponent") else None
        pr = service.project_ctx(ctx, o["player"], o["market"], o["line"], team=o.get("team"),
                                 opponent=o.get("opponent")) if pl else {}
        out["rows"].append({"player": o["player"], "group_key": k, "team": o.get("team"),
                            "opponent": o.get("opponent"), "start": o.get("start"), "market": o["market"],
                            "line": o["line"], "matched": bool(pl), "bo3_id": (pl or {}).get("id"),
                            "bo3_nickname": (pl or {}).get("nickname"), "maps_stored": len(rows or []),
                            "newest_map": (rows or [{}])[0].get("date") if rows else None,
                            "opponent_matched": bool(opp), "priced": bool(pr and pr.get("lean")),
                            "projection": (pr or {}).get("projection"), "lean": (pr or {}).get("lean")})
    rr = out["rows"]
    out["matched"] = sum(1 for r in rr if r["matched"])
    out["priced"] = sum(1 for r in rr if r["priced"])
    out["opponent_matched"] = sum(1 for r in rr if r["opponent_matched"])
    out["unmatched_names"] = [r["player"] + " (" + str(r["team"]) + ")" for r in rr if not r["matched"]]
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
