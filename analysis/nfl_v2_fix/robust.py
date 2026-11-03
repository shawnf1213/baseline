"""Robustness of fixed v2 vs v1 on the harness events: per week (2026), a
paired bootstrap of the hit-rate and Brier differences, and the starters-only
slice (trailing volume >= 5 targets / 12 carries / any QB) that looks most like
the players books post lines for. Prints markdown."""
import random

import _env  # noqa: F401
import score


def paired(rows, a, b, n_boot=2000, seed=7):
    """Bootstrap the difference (a - b) in hit rate and Brier on the same events."""
    ev = []
    for r in rows:
        if r["actual"] == r["line"]:
            continue
        pa, la = score.p_over(a, r["prop"], r[f"{a}_mu"], r["line"], r.get(f"{a}_vol"))
        pb, lb = score.p_over(b, r["prop"], r[f"{b}_mu"], r["line"], r.get(f"{b}_vol"))
        if pa is None or pb is None:
            continue
        y = 1 if r["actual"] > r["line"] else 0
        ha = 1 if (la == "OVER") == (y == 1) else 0
        hb = 1 if (lb == "OVER") == (y == 1) else 0
        ev.append((ha - hb, (pa - y) ** 2 - (pb - y) ** 2))
    rng = random.Random(seed)
    n = len(ev)
    dh = sum(e[0] for e in ev) / n
    db = sum(e[1] for e in ev) / n
    bh, bb = [], []
    for _ in range(n_boot):
        s = [ev[rng.randrange(n)] for _ in range(n)]
        bh.append(sum(e[0] for e in s) / n)
        bb.append(sum(e[1] for e in s) / n)
    bh.sort()
    bb.sort()
    lo, hi = int(0.025 * n_boot), int(0.975 * n_boot) - 1
    return n, dh, bh[lo], bh[hi], sum(1 for x in bh if x <= 0) / n_boot, db, bb[lo], bb[hi]


def main():
    df = score.load_harness()
    sets = {}
    for s in (2025, 2026):
        d = df[df["season"] == s].to_dict("records")
        for r in d:
            r["line"] = r["proxy_line"]
        sets[f"proxy-{s}"] = d
    sets["proxy-2025+2026"] = sets["proxy-2025"] + sets["proxy-2026"]
    sets["book-2026"] = score.book_rows(df[df["season"] == 2026])
    print("### Paired bootstrap, fixed v2 minus v1 (2,000 resamples of events)\n")
    print("| set | n | hit diff | 95% CI | P(diff <= 0) | Brier diff | 95% CI |")
    print("|---|---|---|---|---|---|---|")
    for nm, rows in sets.items():
        n, dh, l1, h1, p0, db, l2, h2 = paired(rows, "fixR", "v1")
        print(f"| {nm} | {n} | {dh:+.4f} | {l1:+.4f} .. {h1:+.4f} | {p0:.3f} | {db:+.4f} | "
              f"{l2:+.4f} .. {h2:+.4f} |")
    print("\n### 2026 by week (proxy lines): hit / Brier, v1 vs v2 as live vs fixed v2\n")
    print("| week | n | v1 | v2 as live | fixed v2 |")
    print("|---|---|---|---|---|")
    for w in range(2, 9):
        rs = [r for r in sets["proxy-2026"] if int(r["week"]) == w]
        cells = []
        for a in ("v1", "v2R", "fixR"):
            m = score.metrics(rs, a)
            cells.append(f"{m['hit']:.3f} / {m['brier']:.4f}")
        print(f"| {w} | {len(rs)} | " + " | ".join(cells) + " |")
    print("\n### Starters only (trailing >= 5 targets, >= 12 carries, or a QB), proxy lines\n")
    print("| set | n | v1 hit / MAE / Brier | v2 as live | fixed v2 |")
    print("|---|---|---|---|---|")
    for nm in ("proxy-2025", "proxy-2026"):
        rs = [r for r in sets[nm]
              if (r["prop"] in ("receptions", "receiving_yards") and r["trail_vol"] >= 5)
              or (r["prop"] == "rush_yards" and r["trail_vol"] >= 12)
              or r["prop"] == "pass_yards"]
        cells = []
        for a in ("v1", "v2R", "fixR"):
            m = score.metrics(rs, a)
            cells.append(f"{m['hit']:.3f} / {m['mae']:.2f} / {m['brier']:.4f}")
        print(f"| {nm} | {len(rs)} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()
