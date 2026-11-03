"""Score sweep_<NAME>.csv variants against v1 / v2-as-live / fixed v2 on the
harness events: proxy-2025, proxy-2026, book-2026 (ALL props and per prop).
usage: python score_sweep.py NAME [NAME ...]"""
import os
import sys

import _env
import score


def main(names):
    import pandas as pd
    df = score.load_harness()
    for i, nm in enumerate(names):
        sw = pd.read_csv(os.path.join(_env.HERE, f"sweep_{nm}.csv"))
        sw = sw.rename(columns={"mu": f"{nm}_mu", "vol": f"{nm}_vol"})
        if "chg" in sw.columns:
            if "chg" in df.columns:
                sw = sw.drop(columns=["chg"])
        df = df.merge(sw, on=["season", "week", "team", "key", "prop"], how="left")
    df = df.dropna(subset=[f"{nm}_mu" for nm in names])
    sets = {}
    for s in (2025, 2026):
        d = df[df["season"] == s].to_dict("records")
        for r in d:
            r["line"] = r["proxy_line"]
        sets[f"proxy-{s}"] = d
    sets["book-2026"] = score.book_rows(df[df["season"] == 2026])
    arms = ["v1", "v2R", "fixR"] + list(names)
    if "chg" in df.columns:
        for s in (2025, 2026):
            sets[f"proxy-{s}-role-change"] = [r for r in sets[f"proxy-{s}"] if r.get("chg") is True
                                              or r.get("chg") == 1]
    for sn, rows in sets.items():
        print(f"\n== {sn} (n {len(rows)})")
        for prop in ("ALL",) + score.PROPS:
            rs = [r for r in rows if prop == "ALL" or r["prop"] == prop]
            line = f"  {prop[:12]:12}"
            for a in arms:
                m = score.metrics(rs, a)
                if m:
                    line += (f" | {a[:10]:10} hit {m['hit']:.3f} mae {m['mae']:6.2f} me {m['me']:+5.2f} "
                             f"br {m['brier']:.4f} ll {m['logloss']:.4f} ov {m['over_share']:.2f}")
            print(line)


if __name__ == "__main__":
    main(sys.argv[1:])
