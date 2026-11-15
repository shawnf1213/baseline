"""Walk-forward replay of the NBA BASE (usage blend + minutes model) on full
seasons, to test the hand-set recency constants and the back-to-back minutes cut
(operator 2026-11-14 "do steps 1-3", step 2).

Mirrors production (nba/usage.py, nba/minutes.py) on the game logs alone:
  * standard path: blend = W x geometric-decayed newest 10 (half-life HL) +
    (1-W) x season mean; per-minute rate = blended stat / mean of newest-10 minutes;
  * early path (n < 30 games this season, 10+ last season): minutes prior = last
    season's mean x 0.954 worth 1 game (0 for a team changer), rate prior = last
    season's per-minute rate worth 6/8/4/8 games, both fading over games 20-30;
  * minutes model: the two-game role trend (both 5+ off the blend, same side ->
    halfway), the 14-day return cut, the back-to-back cut; no injury text, no
    spread (those terms are equal across the variants tested here).
Scored on every player-game the board could price (projected minutes >= 12, and
for rates, actual minutes >= 12): minutes error, and each stat's error at the
ACTUAL minutes (the rate's own error), and at the projected minutes (the full base).
No lines, no outcomes in any input: walk-forward, games strictly before the date.
"""
import collections as C
import json
import math
import os
import sys

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
CACHE = os.getenv("NBA_LOGS", r"E:\baseline\backend\nba\_cache")
HERE = os.path.dirname(os.path.abspath(__file__))
STATS = ("pts", "reb", "ast", "fg3m")
PRIOR_RATE_WEIGHT = {"pts": 6.0, "reb": 8.0, "ast": 4.0, "fg3m": 8.0}


def norm(s):
    import unicodedata as ud
    s = "".join(c for c in ud.normalize("NFKD", str(s or "")) if not ud.combining(c))
    return " ".join(s.lower().replace(".", "").replace("-", " ").replace("'", "").split())


def load(season):
    df = pd.read_parquet(os.path.join(CACHE, f"player_game_logs_{season}.parquet"))
    df = df[df["min"].fillna(0) > 0].copy()
    df["key"] = df["player_name"].map(norm)
    df["game_date"] = pd.to_datetime(df["game_date"])
    for c in ("min", *STATS):
        df[c] = df[c].astype(float).fillna(0.0)
    return df.sort_values(["game_date", "game_id"])


def decayed(vals, hl):
    """vals newest first; geometric decay over the newest 10."""
    v = vals[:10]
    if not len(v):
        return 0.0
    lam = math.log(2) / hl
    w = np.exp(-lam * np.arange(len(v)))
    return float(np.dot(v, w) / w.sum())


def blend(vals, W, hl):
    return W * decayed(vals, hl) + (1 - W) * float(np.mean(vals))


def role_mix(base):
    return 1.0 if base >= 28 else 0.0 if base <= 20 else (base - 20) / 8.0


def build(season):
    """Every player-game of `season` with what the base needs, walk-forward."""
    cur = load(season)
    prev = load(season - 1)
    team_dates = {t: set(g["game_date"]) for t, g in cur.groupby("team_abbreviation")}
    prev_by = {k: g.sort_values("game_date", ascending=False) for k, g in prev.groupby("key")}
    out = []
    for key, g in cur.groupby("key"):
        g = g.sort_values("game_date")
        mins = g["min"].to_numpy()
        stats = {s: g[s].to_numpy() for s in STATS}
        dates = g["game_date"].tolist()
        teams = g["team_abbreviation"].tolist()
        pv = prev_by.get(key)
        p_ok = pv is not None and len(pv) >= 10
        p_team = pv["team_abbreviation"].iloc[0] if p_ok else None
        p_min = float(pv["min"].mean()) if p_ok else None
        p_rate = ({s: float(pv[s].sum() / pv["min"].sum()) for s in STATS} if p_ok and pv["min"].sum() > 0 else None)
        for i in range(len(g)):
            n = i                       # games before this one
            d = dates[i]
            if not p_ok and n < 8:
                continue
            hist_m = mins[:i][::-1]     # newest first
            hist_s = {s: stats[s][:i][::-1] for s in STATS}
            b2b = (d - pd.Timedelta(days=1)) in team_dates.get(teams[i], set())
            days_since = int((d - dates[i - 1]).days) if i else None
            out.append({"key": key, "date": d, "n": n, "p_ok": p_ok, "moved": bool(p_ok and teams[i] != p_team),
                        "p_min": p_min, "p_rate": p_rate, "hist_m": hist_m, "hist_s": hist_s,
                        "b2b": b2b, "days_since": days_since,
                        "act_m": float(mins[i]), "act": {s: float(stats[s][i]) for s in STATS}})
    return out


def base_for(r, Wm, HLm, Wr, HLr, prior_scale=1.0):
    """(minutes_base, per_min{stat}) for one player-game under the constants."""
    n = r["n"]
    hm = r["hist_m"]
    early = r["p_ok"] and n < 30
    if early:
        fade = 1.0 if n <= 20 else max(0.0, (30 - n) / 10.0)
        k_min = 0.0 if r["moved"] else 1.0 * fade
        if n == 0 and k_min <= 0:
            return None
        c_min = blend(hm, Wm, HLm) if n else 0.0
        minutes = ((n * c_min) + k_min * r["p_min"] * 0.954) / (n + k_min)
        m10 = float(np.mean(hm[:10])) if n else 0.0
        pm = {}
        for s in STATS:
            num = den = 0.0
            if n and m10 > 0:
                num += n * blend(r["hist_s"][s], Wr, HLr) / m10
                den += n
            k = PRIOR_RATE_WEIGHT[s] * fade * prior_scale
            if r["p_rate"] is not None and k > 0:
                num += k * r["p_rate"][s]
                den += k
            pm[s] = num / den if den else 0.0
        return minutes, pm
    if n < 8:
        return None
    minutes = blend(hm, Wm, HLm)
    m10 = float(np.mean(hm[:10]))
    pm = {s: (blend(r["hist_s"][s], Wr, HLr) / m10 if m10 > 0 else 0.0) for s in STATS}
    return minutes, pm


def minutes_model(r, base, trend=True, b2b=True, ret=True, trend_delta=5.0, trend_w=0.5, trend_k=2):
    m = base
    hm = r["hist_m"]
    if trend and len(hm) >= trend_k:
        recent = hm[:trend_k]
        lastk = float(np.mean(recent))
        same = all(x - base >= trend_delta for x in recent) or all(base - x >= trend_delta for x in recent)
        if abs(lastk - base) >= trend_delta and same:
            m += trend_w * (lastk - base)
    if ret and isinstance(r["days_since"], int) and r["days_since"] >= 14:
        m = min(m * 0.85, 28.0)
    if b2b and r["b2b"]:
        mix = role_mix(base)
        m *= 0.985 + (0.97 - 0.985) * mix
    return max(0.0, min(40.0, m))


def score(rows, Wm=0.65, HLm=5.0, Wr=0.65, HLr=5.0, prior_scale=1.0, **mm):
    em, er = [], {s: [] for s in STATS}
    ef = {s: [] for s in STATS}
    b2b_e = []
    for r in rows:
        b = base_for(r, Wm, HLm, Wr, HLr, prior_scale)
        if b is None:
            continue
        mb, pm = b
        m = minutes_model(r, mb, **mm)
        if m < 12:
            continue
        em.append(r["act_m"] - m)
        if r["b2b"]:
            b2b_e.append(r["act_m"] - m)
        if r["act_m"] >= 12:
            for s in STATS:
                er[s].append(r["act"][s] - r["act_m"] * pm[s])
                ef[s].append(r["act"][s] - m * pm[s])
    f = lambda xs: (round(float(np.mean(np.abs(xs))), 4), round(float(np.mean(xs)), 4), len(xs))
    return {"minutes": f(em), "b2b_minutes": f(b2b_e) if b2b_e else None,
            "rate_at_actual": {s: f(er[s]) for s in STATS}, "full_base": {s: f(ef[s]) for s in STATS}}


if __name__ == "__main__":
    seasons = [int(s) for s in (sys.argv[1:] or ["2025", "2026"])]
    res = {}
    for season in seasons:
        rows = build(season)
        print(f"\n===== season {season}: {len(rows)} player-games", flush=True)
        live = score(rows)
        res[(season, "live")] = live
        print("LIVE  minutes MAE/bias/n", live["minutes"], " b2b", live["b2b_minutes"])
        print("      rate@actual", {s: live["rate_at_actual"][s][:2] for s in STATS})
        print("      full base  ", {s: live["full_base"][s][:2] for s in STATS})
        # Minutes variants
        print("-- minutes variants (minutes MAE, bias)")
        for (Wm, HLm) in ((0.8, 5.0), (0.5, 5.0), (0.35, 5.0), (0.65, 3.0), (0.65, 8.0), (0.8, 3.0), (1.0, 5.0)):
            s_ = score(rows, Wm=Wm, HLm=HLm)
            print(f"   Wm {Wm:.2f} HLm {HLm:.0f}: minutes {s_['minutes'][:2]}  full pts {s_['full_base']['pts'][:2]}")
        for label, kw in (("no b2b cut", {"b2b": False}), ("no trend", {"trend": False}),
                          ("trend delta 3", {"trend_delta": 3.0}), ("trend w 0.75", {"trend_w": 0.75}),
                          ("trend k3", {"trend_k": 3}), ("no return cut", {"ret": False})):
            s_ = score(rows, **kw)
            print(f"   {label:14s}: minutes {s_['minutes'][:2]} b2b {s_['b2b_minutes'][:2] if s_['b2b_minutes'] else None}  "
                  f"full pts {s_['full_base']['pts'][:2]}")
        # Rate variants
        print("-- rate variants (rate error at actual minutes: MAE per stat)")
        for (Wr, HLr, ps) in ((0.5, 5.0, 1.0), (0.35, 5.0, 1.0), (0.2, 5.0, 1.0), (0.0, 5.0, 1.0),
                              (0.65, 10.0, 1.0), (0.5, 10.0, 1.0), (0.65, 5.0, 2.0), (0.35, 5.0, 2.0)):
            s_ = score(rows, Wr=Wr, HLr=HLr, prior_scale=ps)
            print(f"   Wr {Wr:.2f} HLr {HLr:.0f} prior x{ps:.0f}: " +
                  "  ".join(f"{s} {s_['rate_at_actual'][s][0]:.4f}" for s in STATS) +
                  "  | full " + "  ".join(f"{s} {s_['full_base'][s][0]:.4f}" for s in STATS))
