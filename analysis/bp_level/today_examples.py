"""Today's (11/24) posted Break Points Won plays through the live mixture and
the candidate (rolling level calibration + level-separated mixture). The live
inputs are the production numbers read back (bp_points matchup base, the
stored p_sel); the levels are the level-calibrated Elo's 365-day levels; the
calibration factor is the latest month the replay reaches (Oct 2026, band
0.75-1.25: 1.06) — the production build would compute today's."""
import math
import sys

sys.path.insert(0, r"E:\baseline\backend")
from src.calculations import props as PR  # noqa: E402

A_LVL = 0.1519
PLAYS = [  # name, live base (bp_points), p_sel, line, L player, L opponent, cal, actual
    ("Schoolkate v Ellis (UNDER 2.5, posted 79, lost 3)", 1.6448, 0.7525, 2.5, 1.292, 0.630, 1.06, 3),
    ("Dellavedova v Moriya (UNDER 3.5, posted 79)", 2.4705, 0.6840, 3.5, 0.184, 0.842, 1.06, None),
]


def cand(p, line, base, la):
    ls = math.exp(A_LVL * (2.0 - la))
    scale = max(PR._BP_SCALE_LO, min(PR._BP_SCALE_HI, base / PR._BP_BASE_POP["ATP"]))
    m = scale / ls
    p3w, p3l = PR._scenario_p3(p, PR._PTGW_SCEN_FIT["ATP"], tour="ATP")
    pr = {"S1": p * (1 - p3w), "S2": p * p3w, "S3": (1 - p) * p3l, "S4": (1 - p) * (1 - p3l)}
    po = mm = 0.0
    means = {}
    for s in ("S1", "S2", "S3", "S4"):
        mu0, sd0 = PR._BP_SCEN_FIT["ATP"]["scen"][s]
        f = scale if s in ("S1", "S2") else ls * (1.0 + (m - 1.0) * PR.BP_LOSS_MATCHUP_WEIGHT)
        means[s] = round(mu0 * f, 2)
        po += pr[s] * PR._count_sf(line, mu0 * f, sd0 * math.sqrt(f))
        mm += pr[s] * mu0 * f
    return po, mm, means, ls


def fair(fn):
    lo, hi = 0.0, 15.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if fn(mid) > 0.5:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


for name, base, p, line, lp, lo, c, act in PLAYS:
    live = PR.bp_scenario_mixture(p, line, base, "ATP")
    la = 0.5 * (lp + lo)
    po, mm, means, ls = cand(p, line, base * c, la)
    f_live = PR.bp_fair_line(p, base, "ATP")
    f_cand = fair(lambda x: cand(p, x, base * c, la)[0])
    print(f"\n{name}")
    print(f"  live:      level {base:.2f}  scenario means {live['scaled_scenario_means']}  mean {live['mixture_mean']:.2f}"
          f"  fair line {f_live:.2f}  P(over {line}) {live['p_over']:.3f}  -> UNDER {100 * (1 - live['p_over']):.1f}%")
    print(f"  candidate: level {base * c:.2f} (x{c:.2f} calibration; match level {la:.2f}, level part x{ls:.3f})  "
          f"scenario means {means}  mean {mm:.2f}  fair line {f_cand:.2f}  P(over {line}) {po:.3f}  -> UNDER {100 * (1 - po):.1f}%"
          + (f"   actual {act}" if act is not None else ""))
