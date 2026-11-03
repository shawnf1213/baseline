"""The candidate Break Points Won mixture, standalone for the backtests
(the shipped copy lives in props.bp_scenario_mixture behind BP_SCEN_ELASTIC).

Same scenario probabilities (props._scenario_p3) and count law (props._count_sf)
as live; only the per-scenario mean and dispersion change:
    live   mu_s = table_s * f_s(L),  f = L in wins, 1 + 0.35 (L - 1) in losses,
           sd_s = table_sd_s * sqrt(f)
    fixed  mu_s = A_s * L^G_s,  var_s = PHI_s * mu_s     (fit_elastic.py, train < 2026-07-01)
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("BP_SCEN_ELASTIC", "0")      # P.* below must be the LIVE mixture
sys.path.insert(0, os.path.join(HERE, "..", "..", "backend"))
from src.calculations import props as P  # noqa: E402
assert not P.BP_SCEN_ELASTIC, "analysis baseline must be the live mixture (BP_SCEN_ELASTIC=0)"

PAR = json.load(open(os.path.join(HERE, "elastic_params.json")))["params"]
try:
    PARP = json.load(open(os.path.join(HERE, "elastic_p_params.json")))["params"]
except Exception:  # noqa: BLE001 — written by fit_elastic_p.py
    PARP = None
ZCLAMP = 2.0            # = props._BP_ELASTIC_Z


def mixture(p_sel, line, level, tour, fmt="best_of_3", par=None, variant="full"):
    """variant: "full"  A_s, G_s, PHI_s all fitted (the candidate)
                "G"     the live table's means and dispersion, fitted elasticities only
                "A"     fitted level-1 means and dispersion, the live scaling (1.0 / 0.35)"""
    par = par or PAR
    if fmt == "best_of_5":
        return P.bp_scenario_mixture(p_sel, line, level * P._BP_BASE_POP_BO5, tour, fmt)
    p_sel = max(0.02, min(0.98, float(p_sel)))
    pfit = P._PTGW_SCEN_FIT.get(tour, P._PTGW_SCEN_FIT["ATP"])
    p3w, p3l = P._scenario_p3(p_sel, pfit, tour=tour)
    pr = {"S1": p_sel * (1 - p3w), "S2": p_sel * p3w, "S3": (1 - p_sel) * p3l, "S4": (1 - p_sel) * (1 - p3l)}
    L = max(P._BP_SCALE_LO, min(P._BP_SCALE_HI, float(level)))
    tab = P._BP_SCEN_FIT[tour]["scen"]
    po = mm = 0.0
    for s in ("S1", "S2", "S3", "S4"):
        q = par[tour][s]
        if variant == "G":
            f = L ** q["G"]
            mu = tab[s][0] * f
            sd = tab[s][1] * math.sqrt(f)
        elif variant == "A":
            f = L if s in ("S1", "S2") else 1.0 + (L - 1.0) * P.BP_LOSS_MATCHUP_WEIGHT
            mu = q["A"] * f
            sd = math.sqrt(q["PHI"] * mu)
        elif variant == "P":
            qp = PARP[tour][s]
            z = max(-ZCLAMP, min(ZCLAMP, math.log(p_sel / (1.0 - p_sel))))
            mu = qp["A"] * L ** qp["G"] * math.exp(qp["H"] * z)
            sd = math.sqrt(qp["PHI"] * mu)
        else:
            mu = q["A"] * L ** q["G"]
            sd = math.sqrt(q["PHI"] * mu)
        po += pr[s] * P._count_sf(line, mu, sd)
        mm += pr[s] * mu
    return {"p_over": max(0.0, min(1.0, po)), "mixture_mean": mm}


def fair(p_sel, level, tour, fmt="best_of_3", par=None, variant="full"):
    return P._mixture_median(lambda x: mixture(p_sel, x, level, tour, fmt, par, variant)["p_over"], 0.0, 15.0)


def live(p_sel, line, level, tour, fmt="best_of_3"):
    base = level * (P._BP_BASE_POP_BO5 if fmt == "best_of_5" else P._BP_BASE_POP[tour])
    m = P.bp_scenario_mixture(p_sel, line, base, tour, fmt)
    return {"p_over": m["p_over"], "mixture_mean": m["mixture_mean"],
            "fair": P.bp_fair_line(p_sel, base, tour, fmt)}
