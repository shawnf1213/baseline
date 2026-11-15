"""Diagnosis of v3's rushing and passing yards from its own walk-forward replay
(h3_<season>.csv) and the graded book lines — components, not outcomes of picks.

For each prop and season:
  - mean error and the CALIBRATION SLOPE of the mean: OLS of actual on mu, and of
    (actual - proxy line) on (mu - proxy line). A forecast whose departures from
    the player's own recent level are right has slope 1; below 1 means it moves
    too far (over-dispersed).
  - the same slope for each part: volume (carries / attempts), efficiency (yards
    per carry / per attempt), and the opponent factor's elasticity (log of the
    efficiency's surprise on log of the factor; 1 = the factor is right).
  - by game script (spread) and by position.
Book lines: (actual - line) on (mu - line) for the graded priced lines.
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


def load():
    fr = [pd.read_csv(os.path.join(_env.OUT, f"h3_{s}.csv")) for s in (2024, 2025, 2026)]
    return pd.concat(fr, ignore_index=True)


def ols(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    m = np.isfinite(x) & np.isfinite(y)
    x, y = x[m], y[m]
    if len(x) < 20 or np.var(x) <= 0:
        return float("nan"), float("nan"), len(x)
    b = np.cov(x, y, bias=True)[0, 1] / np.var(x)
    a = y.mean() - b * x.mean()
    resid = y - a - b * x
    se = math.sqrt(np.sum(resid ** 2) / max(1, len(x) - 2) / (np.var(x) * len(x)))
    return b, se, len(x)


def report(df, label):
    print(f"\n===== {label} (n {len(df)}) =====")
    for prop in ("rush_yards", "pass_yards", "receiving_yards", "receptions"):
        d = df[df["prop"] == prop]
        if not len(d):
            continue
        err = d["actual"] - d["mu"]
        b, se, n = ols(d["mu"], d["actual"])
        dd = d.dropna(subset=["proxy_line"])
        b2, se2, n2 = ols(dd["mu"] - dd["proxy_line"], dd["actual"] - dd["proxy_line"])
        print(f"{prop:16s} n {len(d):5d} bias {err.mean():+7.2f} MAE {err.abs().mean():6.2f} | "
              f"slope actual~mu {b:.3f}±{se:.3f} | slope (a-proxy)~(mu-proxy) {b2:.3f}±{se2:.3f} (n {n2})")


def components(df, label):
    print(f"\n----- components: {label} -----")
    # rushing: carries and yards per carry
    d = df[(df["prop"] == "rush_yards")]
    for pos, dp in (("ALL", d), ("RB", d[d["pos"] == "RB"]), ("QB", d[d["pos"] == "QB"]),
                    ("WR/TE", d[d["pos"].isin(["WR", "TE"])])):
        if len(dp) < 30:
            continue
        b_v, se_v, n_v = ols(dp["carries"], dp["a_car"])
        x = dp[dp["a_car"] > 0]
        eff_pred = x["mu"] / x["carries"].where(x["carries"] > 0)
        eff_act = x["a_rush_yds"] / x["a_car"]
        # carry-weighted efficiency slope
        b_e, se_e, n_e = ols(eff_pred, eff_act)
        print(f"rush {pos:5s} n {len(dp):5d} | carries bias {np.mean(dp['a_car'] - dp['carries']):+.2f} "
              f"slope {b_v:.3f}±{se_v:.3f} | ypc pred {np.nanmean(eff_pred):.2f} act(sum) "
              f"{x['a_rush_yds'].sum() / x['a_car'].sum():.2f} slope {b_e:.3f}±{se_e:.3f} | "
              f"mu bias {np.mean(dp['actual'] - dp['mu']):+.2f}")
        # opponent factor elasticity on the per-carry surprise vs the player's own rate
        y = np.log((x["a_rush_yds"].clip(lower=0) + 4.0 * 2) / (x["a_car"] * x["ypc"] + 4.0 * 2))
        b_o, se_o, n_o = ols(np.log(x["of_ypc"]), y)
        print(f"     opp-factor elasticity (ypc) {b_o:.3f}±{se_o:.3f} n {n_o}; of_ypc sd {np.std(np.log(x['of_ypc'])):.3f}")
    d = df[df["prop"] == "pass_yards"]
    if len(d):
        b_v, se_v, _ = ols(d["pass_attempts"], d["a_att"])
        x = d[d["a_att"] > 0]
        ypa_pred = x["mu"] / x["pass_attempts"]
        ypa_act = x["a_pass_yds"] / x["a_att"]
        b_e, se_e, _ = ols(ypa_pred, ypa_act)
        print(f"pass QB n {len(d)} | att bias {np.mean(d['a_att'] - d['pass_attempts']):+.2f} slope {b_v:.3f}±{se_v:.3f}"
              f" | ypa pred {np.nanmean(ypa_pred):.2f} act {x['a_pass_yds'].sum() / x['a_att'].sum():.2f} "
              f"slope {b_e:.3f}±{se_e:.3f}")
        own = x["cmp"] * x["ypcmp"]
        y = np.log((x["a_pass_yds"] + 7.0 * 5) / (x["a_att"] * own + 7.0 * 5))
        b_o, se_o, n_o = ols(np.log(x["of_ypa"]), y)
        print(f"     opp-factor elasticity (ypa) {b_o:.3f}±{se_o:.3f} n {n_o}; of_ypa sd {np.std(np.log(x['of_ypa'])):.3f}")
        # own-rate (shrunk) slope: actual ypa on own shrunk ypa
        b_r, se_r, _ = ols(own, ypa_act)
        b_r2, se_r2, _ = ols(x["obs_cmp"] * x["obs_ypcmp"], ypa_act)
        print(f"     ypa on own shrunk {b_r:.3f}±{se_r:.3f}; on own OBSERVED {b_r2:.3f}±{se_r2:.3f}")
        # team pass attempts: projected dropbacks*(1-sack)*ds vs actual — by spread
        for lo, hi in ((-30, -7), (-7, -3), (-3, 3), (3, 7), (7, 30)):
            s = d[(d["spread"] >= lo) & (d["spread"] < hi)]
            if len(s) > 30:
                print(f"     spread [{lo},{hi}) n {len(s)} att bias {np.mean(s['a_att'] - s['pass_attempts']):+.2f} "
                      f"yds bias {np.mean(s['actual'] - s['mu']):+.1f}")
    d = df[df["prop"] == "receiving_yards"]
    if len(d):
        b_v, se_v, _ = ols(d["targets"], d["a_tgt"])
        x = d[d["a_tgt"] > 0]
        b_e, se_e, _ = ols(x["mu"] / x["targets"], x["a_rec_yds"] / x["a_tgt"])
        y = np.log((x["a_rec_yds"] + 8.0 * 3) / (x["a_tgt"] * x["ypt"] + 8.0 * 3))
        b_o, se_o, n_o = ols(np.log(x["of_ypa"]), y)
        print(f"recv n {len(d)} | targets bias {np.mean(d['a_tgt'] - d['targets']):+.2f} slope {b_v:.3f}±{se_v:.3f}"
              f" | ypt slope {b_e:.3f}±{se_e:.3f} | opp elasticity (ypa) {b_o:.3f}±{se_o:.3f}")


def book(df):
    rows = json.load(open(_env.PRICED, encoding="utf-8"))["rows"]
    from nfl.usage import _norm_player
    idx = {}
    for r in df[df["season"] == 2026].to_dict("records"):
        idx[(r["team"], r["key"], int(r["week"]), r["prop"])] = r
    out = []
    for r in rows:
        if r.get("status") != "graded" or r.get("result") not in ("W", "L", "PUSH"):
            continue
        k = (r.get("team"), _norm_player(r.get("player")), int(r.get("week") or 0), r.get("prop_type"))
        h = idx.get(k)
        out.append({"ver": r["model_version"], "prop": r["prop_type"], "line": float(r["line"]),
                    "actual": float(r["result_value"]), "mu_prod": float(r["projection_mean"]),
                    "mu_h": h["mu"] if h else None, "lean": r.get("lean"), "p_side": r.get("p_side"),
                    "week": r.get("week"), "pos": r.get("position"), "player": r.get("player"),
                    "result": r.get("result")})
    b = pd.DataFrame(out)
    print("\n===== book lines: production mu vs this replay's v3 mu =====")
    for ver in sorted(b["ver"].unique()):
        x = b[(b["ver"] == ver) & b["mu_h"].notna()]
        print(f"{ver}: matched {len(x)} of {int((b['ver'] == ver).sum())}; "
              f"mean ratio replay/prod {np.mean(x['mu_h'] / x['mu_prod']):.3f}, "
              f"corr {np.corrcoef(x['mu_h'], x['mu_prod'])[0, 1]:.3f}")
    print("\n===== book lines: (actual - line) on (mu_prod - line), per version and prop =====")
    for ver in sorted(b["ver"].unique()):
        for prop in ("rush_yards", "pass_yards", "receiving_yards", "receptions"):
            x = b[(b["ver"] == ver) & (b["prop"] == prop)]
            if len(x) < 20:
                continue
            bb, se, n = ols(x["mu_prod"] - x["line"], x["actual"] - x["line"])
            print(f"{ver} {prop:16s} n {n:4d} slope {bb:+.3f}±{se:.3f} | mean(mu-line) "
                  f"{np.mean(x['mu_prod'] - x['line']):+.2f} mean(actual-line) {np.mean(x['actual'] - x['line']):+.2f}"
                  f" | mean(line) {x['line'].mean():.1f}")
    return b


if __name__ == "__main__":
    df = load()
    for s in (2024, 2025, 2026):
        report(df[df["season"] == s], f"season {s}")
    for s in (2025, 2026):
        components(df[df["season"] == s], f"season {s}")
    components(df[df["season"].isin([2024, 2025])], "2024+2025")
    book(df)
