"""Break Points Won: the match-up level trusted only as far as its data —
SHADOW (FREEZE_LOG 34, `bp-rel-1`).

Operator, 2026-10-19 (on "why isn't confidence based on strength of the data
and numbers supporting the projection?"): build the projection's own
uncertainty — sample size, how well the sources agree — in, and let the
forward test check it.

WHAT THE MEASUREMENT SAID. Walk-forward on the stored match statistics (67,890
board-level returner-matches, fit 2025-01..2026-03, holdout 2026-04..10-18),
replaying the live chain's core level (0.5 x the server's break points faced +
0.5 x the returner's chances created, each with the chain's own thin-sample
step shrinkage, x the returner's conversion):
  - The level is used at full strength, and most of its distance from average
    is noise. With 10 surface matches a side only ~1/3 of it is real; with
    25-50, about half. The chain's step shrinkage stops at 10 matches.
  - The SPREAD was not the problem: the scenario law already carries the whole
    population's spread. Making it coherent (within-match-up spread plus the
    level's remaining uncertainty) adds a little; the level adds most.
  - Part of every level's distance from average is REAL structure (surface,
    tour level), so the level is shrunk toward the REALISED centre of its cell
    (tour x surface x level), not toward one tour-wide number. Against the
    scenario fits, ATP tour-level hard courts break ~11% less than assumed and
    Challengers ~8% more.
  - Source agreement (server-side vs returner-side estimates) added nothing out
    of sample and is not used. A heavy-tailed prior was tried: the data found
    no separate group of extreme players.
  Holdout (higher log score / lower RPS / lower calibration error are better):
      live plug-in        log score -1.6989   RPS 0.7578   ECE 4.68 pts
      this model          log score -1.6749   RPS 0.7460   ECE 3.60 pts

THE MODEL. x = log(level / population), c = the cell's realised centre,
    R = 1 / (1 + Ks / n_server_surface + Kr / n_returner_surface)
    log level ~ N(c + R (x - c), (1 - R) tau^2_tour)
per scenario the count law keeps its fitted mean and the live dispersion rule,
with the between-match-up share mu^2 tau^2 taken out of its variance (it is
put back, exactly, by integrating over the level); 9-point Gauss-Hermite.
With R = 1 and tau^2 = 0 it IS the live mixture (unit-tested).
"""
from __future__ import annotations

import math

MODEL = "bp-rel-1"
KS, KR = 5.6712, 24.5238            # server / returner surface matches worth the prior
TAU2 = {"ATP": 0.00426, "WTA": 0.02326}
# The realised level of each cell against the scenario fits (fit window).
CENTRE = {
    ("ATP", "Clay", "lower"): 0.1501, ("ATP", "Clay", "tour"): -0.0481,
    ("ATP", "Grass", "lower"): -0.2641, ("ATP", "Grass", "tour"): -0.2450,
    ("ATP", "Hard", "lower"): 0.0783, ("ATP", "Hard", "tour"): -0.1143,
    ("WTA", "Clay", "lower"): 0.1161, ("WTA", "Clay", "tour"): 0.0317,
    ("WTA", "Grass", "lower"): -0.0946, ("WTA", "Grass", "tour"): -0.1249,
    ("WTA", "Hard", "lower"): 0.0100, ("WTA", "Hard", "tour"): -0.0440,
}
_GH_X = (-3.190993201781528, -2.266580584531843, -1.468553289216668, -0.723551018752838, 0.0,
         0.723551018752838, 1.468553289216668, 2.266580584531843, 3.190993201781528)
_GH_W = (3.960697726326436e-05, 0.004943624275536941, 0.08847452739437664, 0.4326515590025556,
         0.720235215606051, 0.4326515590025556, 0.08847452739437664, 0.004943624275536941,
         3.960697726326436e-05)


# The live count is the player's CAREER surface record (blended_stats:
# surface_matches = ss_career_matches), while the estimate is a tiered blend
# leaning on the last 20 and last 5. The study measured surface matches inside
# the last 50 played — so a count is used up to 50, the evidence's range, and
# no further: an 80-match career does not make a recency-weighted rate 80
# matches reliable (its effective sample under the blend weights is ~42).
N_CAP = 50


def reliability(n_server, n_returner) -> float:
    ns = min(N_CAP, max(float(n_server or 0), 0.5))
    nr = min(N_CAP, max(float(n_returner or 0), 0.5))
    return 1.0 / (1.0 + KS / ns + KR / nr)


def mixture(p_sel, prop_line, base_proj, tour="ATP", match_format="best_of_3",
            mean_hold=None, hold_gap=None, surface="Hard", level="main",
            n_server=0, n_returner=0, r_override=None, tau2_override=None) -> dict | None:
    """P(over) for Break Points Won with the level trusted by its data. Same
    scenario probabilities, fits and count law as props.bp_scenario_mixture."""
    from .calculations import props as P
    if not isinstance(base_proj, (int, float)) or base_proj <= 0 or prop_line is None:
        return None
    t = "ATP" if str(tour or "ATP").upper() == "ATP" else "WTA"
    is_bo5 = match_format == "best_of_5"
    base_pop = P._BP_BASE_POP_BO5 if is_bo5 else P._BP_BASE_POP.get(t, P._BP_BASE_POP["ATP"])
    x = math.log(float(base_proj) / base_pop)
    surf = surface if surface in ("Hard", "Clay", "Grass") else "Hard"
    lvl = "lower" if str(level or "main") == "chall" else "tour"
    # Best-of-five has its own fit, made on the Slams themselves: centre 0.
    c = 0.0 if is_bo5 else CENTRE.get((t, surf, lvl), 0.0)
    R = reliability(n_server, n_returner) if r_override is None else float(r_override)
    tau2 = TAU2[t] if tau2_override is None else float(tau2_override)
    m = c + R * (x - c)
    sdv = math.sqrt(max(0.0, (1.0 - R) * tau2))
    p_sel = max(0.02, min(0.98, float(p_sel)))
    pfit = P._PTGW_SCEN_BO5 if is_bo5 else P._PTGW_SCEN_FIT.get(t, P._PTGW_SCEN_FIT["ATP"])
    p3_win, p3_lose = P._scenario_p3(p_sel, pfit, mean_hold=mean_hold, tour=tour, hold_gap=hold_gap)
    probs = {"S1": p_sel * (1.0 - p3_win), "S2": p_sel * p3_win,
             "S3": (1.0 - p_sel) * p3_lose, "S4": (1.0 - p_sel) * (1.0 - p3_lose)}
    bfit = (P._BP_SCEN_BO5 if is_bo5 else P._BP_SCEN_FIT.get(t, P._BP_SCEN_FIT["ATP"]))["scen"]
    lw = P.BP_LOSS_MATCHUP_WEIGHT
    nodes = ((0.0, 1.0),) if sdv == 0.0 else tuple(zip(_GH_X, _GH_W))
    p_over = 0.0
    mean = 0.0
    for xj, wj in nodes:
        wt = wj / math.sqrt(math.pi) if sdv else 1.0
        f = max(P._BP_SCALE_LO, min(P._BP_SCALE_HI, math.exp(m + math.sqrt(2.0) * xj * sdv)))
        for s in ("S1", "S2", "S3", "S4"):
            mu, sd = bfit[s]
            win = s in ("S1", "S2")
            g = f if win else 1.0 + (f - 1.0) * lw
            dg = 1.0 if win else lw
            within = max(0.25 * mu, sd * sd - mu * mu * dg * dg * tau2)
            mu_s = mu * g
            sd_s = math.sqrt(within * g) if P.BP_SD_SQRT_SCALE else math.sqrt(within) * g
            p_over += wt * probs[s] * P._count_sf(prop_line, mu_s, sd_s)
            mean += wt * probs[s] * mu_s
    return {"model": MODEL, "p_over": round(max(0.0, min(1.0, p_over)), 4), "mean": round(mean, 3),
            "level_live": round(float(base_proj) / base_pop, 3), "level_rel": round(math.exp(m), 3),
            "reliability": round(R, 3), "centre": round(math.exp(c), 3), "cell": f"{t}|{surf}|{lvl}",
            "n_server": n_server, "n_returner": n_returner, "tau2": tau2}
