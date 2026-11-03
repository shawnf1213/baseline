"""Summarise decompose_<season>.csv: which factor of v2 runs low.

Board-relevant player-games: played that week, and a trailing four-game mean
of at least 3 targets (receivers) / 6 carries (backs) — the props' volume
floors. Ratios are sum(actual) / sum(projected) so big players weigh more.

Arms (decompose.py): replay = who actually played (Entry 64's acceptance
replay); prodA = production's rotation with no report; prodB = with a
perfect OUT list; prodR = with the rebuilt report (what production saw);
fix1R = prodR + participation weights only; fixR = prodR + the full
NFL_V2_FIX; fixA = prodA + the full fix.
usage: python summarise_decomp.py [season]
"""
import os
import sys

import _env

SEASON = int(sys.argv[1]) if len(sys.argv) > 1 else 2026
ALL_ARMS = ("replay", "prodA", "fixA", "prodB", "prodR", "fix1R", "fixR")
TIER_ARMS = ("replay", "prodR", "fix1R", "fixR")


def ratio(a, b):
    sa, sb = float(a.sum()), float(b.sum())
    return sa / sb if sb else float("nan")


def main():
    import pandas as pd
    df = pd.read_csv(os.path.join(_env.HERE, f"decompose_{SEASON}.csv"))
    arms = [x for x in ALL_ARMS if f"{x}_targets" in df.columns]
    tarms = [x for x in TIER_ARMS if f"{x}_targets" in df.columns]
    tg = df.drop_duplicates(["week", "team"])
    print(f"== {SEASON} team volume (n team-games {len(tg)}) — actual / projected ==")
    for a, p in (("team_targets", "tv_targets"), ("team_carries", "tv_carries"),
                 ("team_dropbacks", "tv_dropbacks"), ("team_plays", "tv_plays")):
        print(f"  {a:15} act {tg[a].mean():6.2f} proj {tg[p].mean():6.2f} ratio {ratio(tg[a], tg[p]):.3f}")
    recv = df[(df["played"]) & (df["pos"].isin(["WR", "TE", "RB"])) & (df["trail_tgt"] >= 3)]
    backs = df[(df["played"]) & (df["pos"] == "RB") & (df["trail_car"] >= 6)]
    for label, d, sh, vol, act_vol, act_sh, trail in (
            ("receivers (trail tgt>=3)", recv, "ts", "targets", "tgt", "ts_act", "trail_tgt"),
            ("backs (trail car>=6)", backs, "cs", "carries", "car", "cs_act", "trail_car")):
        print(f"== {label}: n {len(d)} ==")
        print(f"  actual {act_vol}/g {d[act_vol].mean():.2f}; trailing-4 {d[trail].mean():.2f}")
        for nm in arms:
            dd = d[d[f"{nm}_{vol}"].notna()]
            print(f"  {nm:6} n {len(dd):4} proj {vol} {dd[f'{nm}_{vol}'].mean():5.2f} "
                  f"act/proj {ratio(dd[act_vol], dd[f'{nm}_{vol}']):.3f} "
                  f"trail/proj {ratio(dd[trail], dd[f'{nm}_{vol}']):.3f} | share proj "
                  f"{dd[f'{nm}_{sh}'].mean():.4f} act {dd[act_sh].mean():.4f} "
                  f"ratio {ratio(dd[act_sh], dd[f'{nm}_{sh}']):.3f} | norm mean "
                  f"{dd[f'{nm}_norm_{sh}'].mean():.3f}")
            if sh == "ts":
                for p, a in (("receptions", "rec"), ("receiving_yards", "rec_yds")):
                    m = dd[f"{nm}_mu_{p}"]
                    print(f"        {p:16} act {dd[a].mean():6.2f} mu {m.mean():6.2f} "
                          f"act/mu {ratio(dd[a], m):.3f}  bias {(dd[a] - m).mean():+.2f}")
                eff = dd["rec_yds"].sum() / max(1, dd["tgt"].sum())
                peff = (dd[f"{nm}_ypt"] * dd[f"{nm}_targets"]).sum() / dd[f"{nm}_targets"].sum()
                ceff = dd["rec"].sum() / max(1, dd["tgt"].sum())
                pceff = (dd[f"{nm}_cr"] * dd[f"{nm}_targets"]).sum() / dd[f"{nm}_targets"].sum()
                print(f"        yds/target act {eff:.3f} proj {peff:.3f} | catch rate act {ceff:.3f} "
                      f"proj {pceff:.3f}")
            else:
                m = dd[f"{nm}_mu_rush_yards"]
                print(f"        rush_yards act {dd['rush_yds'].mean():6.2f} mu {m.mean():6.2f} "
                      f"act/mu {ratio(dd['rush_yds'], m):.3f} bias {(dd['rush_yds'] - m).mean():+.2f}")
                eff = dd["rush_yds"].sum() / max(1, dd["car"].sum())
                peff = (dd[f"{nm}_ypc"] * dd[f"{nm}_carries"]).sum() / dd[f"{nm}_carries"].sum()
                print(f"        yds/carry act {eff:.3f} proj {peff:.3f}")
    print("== receivers by trailing-4 target share tier: projected targets (act/proj) per arm ==")
    recv = recv.copy()
    recv["tier"] = pd.cut(recv["trail_ts"], [0, 0.10, 0.15, 0.20, 0.25, 1.0])
    for t, d in recv.groupby("tier", observed=True):
        s = f"  {str(t):14} n {len(d):4} act tgt {d['tgt'].mean():5.2f} trail {d['trail_tgt'].mean():5.2f}"
        for nm in tarms:
            dd = d[d[f"{nm}_targets"].notna()]
            s += f" | {nm} {dd[f'{nm}_targets'].mean():5.2f} ({ratio(dd['tgt'], dd[f'{nm}_targets']):.3f})"
        print(s)
    print("== backs by trailing-4 carry share tier: projected carries (act/proj) per arm ==")
    backs = backs.copy()
    backs["tier"] = pd.cut(backs["trail_cs"], [0, 0.25, 0.40, 0.55, 0.70, 1.0])
    for t, d in backs.groupby("tier", observed=True):
        s = f"  {str(t):14} n {len(d):4} act car {d['car'].mean():5.2f} trail {d['trail_car'].mean():5.2f}"
        for nm in tarms:
            dd = d[d[f"{nm}_carries"].notna()]
            s += f" | {nm} {dd[f'{nm}_carries'].mean():5.2f} ({ratio(dd['car'], dd[f'{nm}_carries']):.3f})"
        print(s)


if __name__ == "__main__":
    main()
