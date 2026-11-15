"""Combined candidates on the two full seasons (and 2026-27 to date), walk-forward,
using replay_base's production mirror. Prints minutes / per-stat full-base MAE
and bias for each arm."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import replay_base as rb  # noqa: E402

ARMS = {
    "live":                 dict(),
    "A no b2b":             dict(b2b=False),
    "B no b2b + min .8/3":  dict(b2b=False, Wm=0.8, HLm=3.0),
    "C B + rate HL10":      dict(b2b=False, Wm=0.8, HLm=3.0, HLr=10.0),
    "D C + trend d3":       dict(b2b=False, Wm=0.8, HLm=3.0, HLr=10.0, trend_delta=3.0),
    "E no b2b + rate HL10": dict(b2b=False, HLr=10.0),
}

if __name__ == "__main__":
    seasons = [int(s) for s in (sys.argv[1:] or ["2025", "2026"])]
    for season in seasons:
        rows = rb.build(season)
        print(f"\n===== season {season}: {len(rows)} player-games", flush=True)
        for name, kw in ARMS.items():
            mm = {k: v for k, v in kw.items() if k in ("b2b", "trend", "ret", "trend_delta", "trend_w", "trend_k")}
            bk = {k: v for k, v in kw.items() if k in ("Wm", "HLm", "Wr", "HLr", "prior_scale")}
            s = rb.score(rows, **bk, **mm)
            print(f"  {name:22s} minutes {s['minutes'][0]:.4f} ({s['minutes'][1]:+.3f}) | full " +
                  "  ".join(f"{k} {s['full_base'][k][0]:.4f} ({s['full_base'][k][1]:+.3f})" for k in rb.STATS) +
                  f" | n {s['minutes'][2]}")
