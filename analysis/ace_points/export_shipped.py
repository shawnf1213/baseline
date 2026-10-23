"""Save the shipped model's arrays (and the study's masks/features) once, so
first-serve variants are compared on exactly the live model's numbers."""
import os, pickle, runpy, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); os.chdir(HERE)
sys.argv = ["shipped_table.py"]
g = runpy.run_path("shipped_table.py", run_name="__st__")
fg = g["g"]
keep = {k: fg[k] for k in ("A", "SP", "FSIN", "SG", "ts", "wta", "ind", "elev_km", "clay", "grass", "hard", "line_a",
                           "train", "valid", "hold", "fitset", "E_SP", "T_HOLD0", "bo5")}
keep.update({"new": g["new"], "r_arr": g["r_arr"]})
pickle.dump(keep, open(os.path.join(HERE, "shipped_arrays.pkl"), "wb"))
print({k: (v.shape if hasattr(v, "shape") else v) for k, v in keep.items()})
