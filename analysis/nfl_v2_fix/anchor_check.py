"""What the market anchor already computed in shadow (dist2.anchored, K 0.30 —
production's conf_market) would do to fixed v2's calibration: same leans,
P(side) pulled toward 0.5. Brier / log loss / bands on proxy and book lines."""
import math

import _env  # noqa: F401
import score
from nfl import dist2 as D2

BANDS = score.BANDS


def run(rows, arm, anchor):
    n = 0
    br = ll = 0.0
    bands = [[0, 0.0, 0] for _ in BANDS]
    for r in rows:
        if r["actual"] == r["line"]:
            continue
        p, lean = score.p_over(arm, r["prop"], r[f"{arm}_mu"], r["line"], r.get(f"{arm}_vol"))
        if p is None:
            continue
        side = p if lean == "OVER" else 1 - p
        if anchor:
            side = D2.anchored(side)
        po = side if lean == "OVER" else 1 - side
        y = 1 if r["actual"] > r["line"] else 0
        win = 1 if (lean == "OVER") == (y == 1) else 0
        pc = min(1 - 1e-6, max(1e-6, po))
        br += (po - y) ** 2
        ll += -(y * math.log(pc) + (1 - y) * math.log(1 - pc))
        n += 1
        for i, (lo, hi) in enumerate(BANDS):
            if lo <= side < hi:
                bands[i][0] += 1
                bands[i][1] += side
                bands[i][2] += win
                break
    bt = " ".join(f"[{int(lo*100)}: {b[0]} {b[1]/b[0]:.3f}->{b[2]/b[0]:.3f}]" for (lo, hi), b in zip(BANDS, bands) if b[0])
    return n, br / n, ll / n, bt


def main():
    df = score.load_harness()
    sets = {}
    for s in (2025, 2026):
        d = df[df["season"] == s].to_dict("records")
        for r in d:
            r["line"] = r["proxy_line"]
        sets[f"proxy-{s}"] = d
    sets["book-2026"] = score.book_rows(df[df["season"] == 2026])
    for nm, rows in sets.items():
        for arm, anc in (("v1", False), ("fixR", False), ("fixR", True)):
            n, b, l, bt = run(rows, arm, anc)
            print(f"{nm:10} {arm:5} {'anchored K0.30' if anc else 'as published  '} n {n} "
                  f"Brier {b:.4f} logloss {l:.4f} {bt}")


if __name__ == "__main__":
    main()
