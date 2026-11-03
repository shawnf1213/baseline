"""The shipped switch, checked against both references on a grid of inputs:

  BP_SCEN_ELASTIC=0      == the pre-fix props.py (git HEAD copy, _props_head.py), every tour
  default (WTA on)       WTA == elastic_model variant "P" (the backtested candidate);
                         ATP and best of five == the pre-fix mixture

usage: python verify_production.py        (spawns itself once per switch setting)
"""
import importlib.util
import itertools
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..", "..", "backend")
GRID = list(itertools.product(("ATP", "WTA"), ("best_of_3", "best_of_5"),
                              (0.05, 0.2, 0.35, 0.5, 0.65, 0.8, 0.95),
                              (0.4, 0.7, 1.0, 1.3, 1.9, 2.4),       # level (base / population)
                              (0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 7.5),  # line
                              (None, 0.62, 0.81)))                    # mean_hold


def run(mode):
    sys.path.insert(0, BACKEND)
    if mode == "head":
        spec = importlib.util.spec_from_file_location("props_head", os.path.join(HERE, "_props_head.py"))
        P = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(P)
    else:
        from src.calculations import props as P
    out = []
    for tour, fmt, ps, lv, line, mh in GRID:
        pop = P._BP_BASE_POP_BO5 if fmt == "best_of_5" else P._BP_BASE_POP[tour]
        m = P.bp_scenario_mixture(ps, line, lv * pop, tour, fmt, mean_hold=mh)
        out.append([m["p_over"], m["mixture_mean"], m.get("scenario_model", "table")])
    if mode == "new_on":
        f = [P.bp_fair_line(ps, lv * (P._BP_BASE_POP[t]), t, "best_of_3")
             for t, ps, lv in (("WTA", 0.8, 1.3), ("WTA", 0.3, 0.7), ("ATP", 0.8, 1.3))]
        out.append(f)
    print(json.dumps(out))


if len(sys.argv) > 1:
    run(sys.argv[1])
    sys.exit(0)

env0 = dict(os.environ, BP_SCEN_ELASTIC="0")
env1 = {k: v for k, v in os.environ.items() if k not in ("BP_SCEN_ELASTIC", "BP_SCEN_ELASTIC_TOURS")}
head = json.loads(subprocess.check_output([sys.executable, __file__, "head"], env=env0))
off = json.loads(subprocess.check_output([sys.executable, __file__, "new_off"], env=env0))
on = json.loads(subprocess.check_output([sys.executable, __file__, "new_on"], env=env1))
fair_on = on.pop()
d_off = max(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(head, off))
print(f"switch OFF vs pre-fix code: {len(head)} grid points, max |diff| {d_off:.2e}")

sys.path.insert(0, HERE)
import elastic_model as EM  # noqa: E402  (BP_SCEN_ELASTIC=0 inside: its P.* is the live mixture)
worst_wta = worst_other = 0.0
n_wta = n_other = 0
for (tour, fmt, ps, lv, line, mh), new, old in zip(GRID, on, head):
    if tour == "WTA" and fmt == "best_of_3":
        if mh is not None:
            continue        # the analysis model has no hold overlay (p3 from p_sel only)
        ref = EM.mixture(ps, line, lv, tour, fmt, variant="P")
        worst_wta = max(worst_wta, abs(new[0] - ref["p_over"]) + abs(new[1] - ref["mixture_mean"]))
        n_wta += 1
        assert new[2] == "bp-elastic-1"
    else:
        worst_other = max(worst_other, abs(new[0] - old[0]) + abs(new[1] - old[1]))
        n_other += 1
        assert new[2] == "table"
print(f"switch ON, WTA best of 3 vs the backtested candidate: {n_wta} points, max |diff| {worst_wta:.2e}")
print(f"switch ON, ATP and best of 5 vs pre-fix code: {n_other} points, max |diff| {worst_other:.2e}")
print("fair lines with the switch on (WTA fav 0.8 L1.3 / WTA dog 0.3 L0.7 / ATP fav):", [round(x, 2) for x in fair_on])
ok = d_off < 1e-12 and worst_wta < 1e-9 and worst_other < 1e-12
print("VERIFIED" if ok else "MISMATCH")
sys.exit(0 if ok else 1)
