"""The before/after table for the SHIPPED configuration (params_final.json):
H=180, recency-weighted coefficients, production's lean rule (mean vs line),
Fantasy Score with each model's aces + double faults and their spreads."""
import json, math, runpy, sys
import numpy as np
sys.argv = ["fit.py", "records_h180.pkl"]
g = runpy.run_path("fit.py", run_name="__fit__")
prm = json.load(open("params_final.json"))
X, rio, E_SP, A, hold, line_a = g["X"], g["rio_new"], g["E_SP"], g["A"], g["hold"], g["line_a"]
cur, df_new, df_cur, wta = g["cur_full"], g["df_new"], g["df_cur"], g["wta"]
FS, line_fs, H, fs_parts, fs_eval, fs_median = g["FS"], g["line_fs"], g["H"], g["fs_parts"], g["fs_eval"], g["fs_median"]
surf4, bucket, top10, p_pois, p_nb = g["surf4"], g["bucket"], g["top10"], g["p_over_pois"], g["p_over_nb"]
new = rio * np.exp(X @ np.array(prm["beta"])) * E_SP
r_arr = np.where(wta > 0, prm["r_ace"]["WTA"], prm["r_ace"]["ATP"])
r_df = np.where(wta > 0, prm["r_df"]["WTA"], prm["r_df"]["ATP"])
N = len(A)
fsn_med, fsn_po = np.full(N, np.nan), np.full(N, np.nan)
for i in H:
    parts = fs_parts(i)
    a, d = new[i], df_new[i]
    av, dv = a + a * a / r_arr[i], d + d * d / r_df[i]
    fsn_med[i] = fs_median(parts, a, av, d, dv)
    if line_fs[i] == line_fs[i]:
        fsn_po[i] = fs_eval(parts, a, av, d, dv, line_fs[i])[1]
fsc_med, fsc_po = g["fs_cur_med"], g["fs_cur_po"]
rows = []
def grp(lab, m):
    hl = m & np.isfinite(line_a)
    ov = A[hl] > line_a[hl]
    hf = m & np.isfinite(fsc_po) & np.isfinite(fsn_po)
    ovf = FS[hf] > line_fs[hf]
    pc, pn = p_pois(line_a[hl], cur[hl]), p_nb(line_a[hl], new[hl], r_arr[hl])
    rows.append(dict(group=lab, n=int(m.sum()), aces_actual=round(A[m].mean(), 2), aces_cur=round(cur[m].mean(), 2),
                     aces_new=round(new[m].mean(), 2), mae_cur=round(np.abs(A[m] - cur[m]).mean(), 3),
                     mae_new=round(np.abs(A[m] - new[m]).mean(), 3),
                     hit_cur=round(((cur[hl] > line_a[hl]) == ov).mean(), 3), hit_new=round(((new[hl] > line_a[hl]) == ov).mean(), 3),
                     brier_cur=round(np.mean((pc - ov) ** 2), 4), brier_new=round(np.mean((pn - ov) ** 2), 4),
                     fs_mae_cur=round(np.abs(FS[m] - fsc_med[m]).mean(), 3), fs_mae_new=round(np.abs(FS[m] - fsn_med[m]).mean(), 3),
                     fs_hit_cur=round(((fsc_po[hf] > .5) == ovf).mean(), 3), fs_hit_new=round(((fsn_po[hf] > .5) == ovf).mean(), 3),
                     fs_brier_cur=round(np.mean((fsc_po[hf] - ovf) ** 2), 4), fs_brier_new=round(np.mean((fsn_po[hf] - ovf) ** 2), 4)))
grp("ALL", hold)
for b in ("bottom 25%", "middle 50%", "top 25%"):
    grp(b, hold & (bucket == b))
grp("top 10%", top10)
for s in ("indoor hard", "outdoor hard", "clay", "grass"):
    grp(s, hold & (surf4 == s))
    grp(s + " / top 25%", hold & (surf4 == s) & (bucket == "top 25%"))
    grp(s + " / top 10%", top10 & (surf4 == s))
json.dump(rows, open("shipped_table.json", "w"), indent=1)
print("group | n | aces act / cur / new | MAE cur / new | hit cur / new | Brier cur / new | FS MAE cur / new | FS hit cur / new | FS Brier cur / new")
for r in rows:
    print(f"{r['group']} | {r['n']} | {r['aces_actual']} / {r['aces_cur']} / {r['aces_new']} | {r['mae_cur']} / {r['mae_new']} | "
          f"{r['hit_cur']} / {r['hit_new']} | {r['brier_cur']} / {r['brier_new']} | {r['fs_mae_cur']} / {r['fs_mae_new']} | "
          f"{r['fs_hit_cur']} / {r['fs_hit_new']} | {r['fs_brier_cur']} / {r['fs_brier_new']}")
