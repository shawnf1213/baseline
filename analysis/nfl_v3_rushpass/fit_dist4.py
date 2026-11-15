"""v4's probability layer, fitted the way _ratios2 / dist2.CAL were (2026-10-25)
but on v4's OWN walk-forward errors under production's information (the h4
replay: the reconstructed report's rotation, participation weights, part-way
normalisation) instead of the v2 replay with known actives.

RESID_TABLE  actual / mu for every player-game (weeks 2+) whose PROJECTED volume
             clears the prop's floor, banded by projected volume (v3's band edges),
             99 percentiles per band.
CAL          per-prop logit calibration p' = sigmoid(a + b logit(p_raw)), fitted by
             maximum likelihood on OUT-OF-SAMPLE events only: each season's proxy-
             line events scored on a table fitted to the seasons before it
             (2024 on 2023, 2025 on 2023-24, 2026 on 2023-25). Pushes out.

Walk-forward sets for the backtest (saved to <OUT>/dist4_walkforward.json):
  for 2025: table 2023-24, CAL on 2024's events      (nothing from 2025)
  for 2026: table 2023-25, CAL on 2024-25's events   (nothing from 2026)
Production (written to backend/nfl/_ratios4.py): table 2023-26 (2026 through the
latest week in the cache), CAL on 2024-26's out-of-sample events.

usage: py fit_dist4.py [--write]
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _env  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from nfl._ratios2 import RESID_TABLE as T2  # noqa: E402
from nfl.model2 import VOLUME_FLOOR  # noqa: E402

PROPS = ("receiving_yards", "receptions", "rush_yards", "pass_yards")
FLOOR = {"receptions": 3.0, "receiving_yards": 3.0, "rush_yards": 6.0, "pass_yards": 15.0}
EDGES = {p: [(b["lo"], b["hi"]) for b in T2[p]] for p in PROPS}


def load(tag="h4"):
    fr = [pd.read_csv(os.path.join(_env.OUT, f"{tag}_{s}.csv")) for s in (2023, 2024, 2025, 2026)]
    return pd.concat(fr, ignore_index=True)


def table(df, seasons):
    out = {}
    for prop in PROPS:
        d = df[(df["prop"] == prop) & df["season"].isin(seasons) & (df["week"] >= 2)
               & (df["mu"] > 0) & (df["vol"] >= VOLUME_FLOOR[prop][1])]
        bands = []
        edges = EDGES[prop]
        for i, (lo, hi) in enumerate(edges):
            if i == 0:
                x = d[d["vol"] < hi]
            elif i == len(edges) - 1:
                x = d[d["vol"] >= lo]
            else:
                x = d[(d["vol"] >= lo) & (d["vol"] < hi)]
            r = (x["actual"] / x["mu"]).values
            q = [round(float(v), 4) for v in np.percentile(r, list(range(1, 100)))] if len(r) else []
            bands.append({"lo": lo, "hi": hi, "n": int(len(r)), "q": q})
        out[prop] = bands
    return out


def _band(bands, vol):
    v = vol if isinstance(vol, (int, float)) and vol == vol else bands[0]["lo"]
    for b in bands:
        if b["lo"] <= v < b["hi"]:
            return b
    return bands[0] if v < bands[0]["lo"] else bands[-1]


def _cdf(q, x):
    if x <= q[0]:
        return 0.01 * (x / q[0]) if q[0] > 0 else 0.01
    if x >= q[-1]:
        return 0.995
    lo, hi = 0, len(q) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if q[mid] < x:
            lo = mid
        else:
            hi = mid
    x0, x1 = q[lo], q[hi]
    frac = (x - x0) / (x1 - x0) if x1 > x0 else 1.0
    return (lo + 1 + frac) / 100.0


def p_raw(tab, prop, mu, line, vol):
    b = _band(tab[prop], vol)
    return min(0.995, max(0.005, 1.0 - _cdf(b["q"], float(line) / mu)))


def events(df, season):
    """Proxy-line events of one season (trail >= floor, a proxy line, no push)."""
    d = df[(df["season"] == season) & df["proxy_line"].notna() & (df["mu"] > 0)].copy()
    d = d[d.apply(lambda r: r["trail_vol"] >= FLOOR[r["prop"]], axis=1)]
    d = d[d["actual"] != d["proxy_line"]]
    return d


def fit_cal(rows):
    """{prop: (a, b)} by maximum likelihood (Newton) on (logit p_raw, y)."""
    out = {}
    for prop in PROPS:
        z = np.array([r[1] for r in rows if r[0] == prop])
        y = np.array([r[2] for r in rows if r[0] == prop])
        if len(z) < 50:
            out[prop] = (0.0, 0.76)
            continue
        def ll(a, b):
            t = np.clip(a + b * z, -30, 30)
            return float(np.sum(y * t - np.log1p(np.exp(t))))

        a, b = 0.0, 0.8
        cur = ll(a, b)
        for _ in range(200):
            t = np.clip(a + b * z, -30, 30)
            p = 1 / (1 + np.exp(-t))
            g = np.array([np.sum(y - p), np.sum((y - p) * z)])
            w = p * (1 - p) + 1e-12
            H = np.array([[np.sum(w), np.sum(w * z)], [np.sum(w * z), np.sum(w * z * z)]])
            step = np.linalg.solve(H + 1e-9 * np.eye(2), g)      # ascent direction
            s = 1.0
            while s > 1e-6:
                na, nb = a + s * step[0], b + s * step[1]
                nl = ll(na, nb)
                if nl >= cur - 1e-12:
                    break
                s *= 0.5
            a, b, cur = na, nb, nl
            if np.max(np.abs(s * step)) < 1e-10:
                break
        out[prop] = (round(float(a), 4), round(float(b), 4))
    return out


def oos_rows(df, season, tab):
    d = events(df, season)
    out = []
    for r in d.itertuples(index=False):
        p = p_raw(tab, r.prop, r.mu, r.proxy_line, r.vol)
        p = min(0.999, max(0.001, p))
        out.append((r.prop, math.log(p / (1 - p)), 1 if r.actual > r.proxy_line else 0))
    return out


def main():
    df = load("h4")
    T = {s: table(df, [x for x in (2023, 2024, 2025, 2026) if x < s]) for s in (2024, 2025, 2026)}
    oos = {s: oos_rows(df, s, T[s]) for s in (2024, 2025, 2026)}
    wf = {
        "2025": {"table": table(df, [2023, 2024]), "cal": fit_cal(oos[2024])},
        "2026": {"table": table(df, [2023, 2024, 2025]), "cal": fit_cal(oos[2024] + oos[2025])},
    }
    prod = {"table": table(df, [2023, 2024, 2025, 2026]),
            "cal": fit_cal(oos[2024] + oos[2025] + oos[2026])}
    with open(os.path.join(_env.OUT, "dist4_walkforward.json"), "w", encoding="utf-8") as f:
        json.dump({"walkforward": wf, "production": prod}, f)
    print("CAL walk-forward 2025:", wf["2025"]["cal"])
    print("CAL walk-forward 2026:", wf["2026"]["cal"])
    print("CAL production      :", prod["cal"])
    print("v3's CAL            :", {"pass_yards": (0.04, 0.80), "receiving_yards": (-0.26, 0.66),
                                    "receptions": (-0.22, 0.64), "rush_yards": (-0.10, 0.74)})
    for prop in PROPS:
        for b4, b2 in zip(prod["table"][prop], T2[prop]):
            print(f"  {prop:16s} {b4['lo']}-{b4['hi']} n {b4['n']:5d} median {b4['q'][49]:.3f} (v3 {b2['q'][49]:.3f}) "
                  f"q10 {b4['q'][9]:.3f} (v3 {b2['q'][9]:.3f}) q90 {b4['q'][89]:.3f} (v3 {b2['q'][89]:.3f})")
    if "--write" in sys.argv:
        write(prod, df)


def write(prod, df):
    seasons = sorted(df["season"].unique().tolist())
    last_w = int(df[df["season"] == max(seasons)]["week"].max())
    lines = ['"""',
             "GENERATED by analysis/nfl_v3_rushpass/fit_dist4.py (2026-11-15) — v4's probability:",
             "actual / v4 projected mean for every player-game 2023-26 (weeks 2+; 2026 through",
             f"week {last_w}) whose projected volume clears the prop floor, priced the way production",
             "prices (the reconstructed injury report's rotation, participation weights, the part-way",
             "normalisation), banded by projected volume on _ratios2's edges, 99 percentiles per band.",
             "v4 keeps v3's per-prop calibration (dist2.CAL). A CAL refitted the same way on v4's",
             "out-of-sample proxy-line events (2024 on a 2023 table, 2025 on 2023-24, 2026 on",
             "2023-25) was tested and made out-of-sample calibration WORSE on the book lines and on",
             "2025 (analysis/nfl_v3_rushpass/results.md), so it is recorded here and not used:",
             "    CAL_REFIT_NOT_USED = {" + ", ".join(f'"{p}": ({a}, {b})' for p, (a, b) in prod["cal"].items()) + "}",
             "Regenerate with the same script; never hand-edit.",
             '"""', "",
             "RESID_TABLE = {"]
    for prop, bands in prod["table"].items():
        lines.append(f'    "{prop}": [')
        for b in bands:
            q = b["q"]
            rows = [", ".join(str(v) for v in q[i:i + 9]) for i in range(0, len(q), 9)]
            lines.append(f'        {{"lo": {b["lo"]}, "hi": {b["hi"]}, "n": {b["n"]},')
            lines.append('         "q": [' + (",\n               ".join(rows)) + "]},")
        lines.append("    ],")
    lines.append("}")
    path = os.path.join(_env.BACKEND, "nfl", "_ratios4.py")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("wrote", path)


if __name__ == "__main__":
    main()
