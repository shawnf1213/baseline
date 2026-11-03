"""One compact before/after table: per data set and prop, v1 / v2 as live /
fixed v2 for n, hit, mean error, MAE, Brier, log loss and the OVER share of
leans. Prints markdown (compact_table.md)."""
import _env  # noqa: F401
import score


def main():
    df = score.load_harness()
    sets = {}
    for s in (2025, 2026):
        d = df[df["season"] == s].to_dict("records")
        for r in d:
            r["line"] = r["proxy_line"]
        sets[f"proxy {s}"] = d
    sets["book 2026"] = score.book_rows(df[df["season"] == 2026])
    print("| set | prop | n | hit v1 / v2 / fix | mean err v1 / v2 / fix | MAE v1 / v2 / fix | "
          "Brier v1 / v2 / fix | log loss v1 / v2 / fix | OVER share v1 / v2 / fix |")
    print("|---|---|---|---|---|---|---|---|---|")
    for nm, rows in sets.items():
        for prop in score.PROPS + ("ALL",):
            rs = [r for r in rows if prop == "ALL" or r["prop"] == prop]
            m = {a: score.metrics(rs, a) for a in ("v1", "v2R", "fixR")}
            if not all(m.values()):
                continue

            def f(k, fmt):
                return " / ".join(format(m[a][k], fmt) for a in ("v1", "v2R", "fixR"))
            print(f"| {nm} | {prop} | {m['fixR']['n']} | {f('hit', '.3f')} | {f('me', '+.2f')} | "
                  f"{f('mae', '.2f')} | {f('brier', '.4f')} | {f('logloss', '.4f')} | "
                  f"{f('over_share', '.2f')} |")


if __name__ == "__main__":
    main()
