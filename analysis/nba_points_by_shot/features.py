"""Walk-forward features for the points-by-shot study. Every number for a game
uses only that player's EARLIER games that season (and his prior season for
the shooting-percentage prior), the way the live usage path does."""
import math
import os
import numpy as np
import pandas as pd

CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "backend", "nba", "_cache")
RECENT_N, HALF, RECENT_W = 10, 5.0, 0.65
_W = np.array([math.exp(-math.log(2) / HALF * i) for i in range(RECENT_N)])


def load(season):
    df = pd.read_parquet(f"{CACHE}/player_game_logs_{season}.parquet")
    df["game_date"] = pd.to_datetime(df["game_date"])
    df["fg2a"] = df["fga"] - df["fg3a"]
    df["fg2m"] = df["fgm"] - df["fg3m"]
    df["season"] = season
    df = df[df["min"] > 0].copy()
    return df


def _blend(newest_first):
    """0.65 x geometric-decay mean of the newest 10 + 0.35 x full mean."""
    v = newest_first[:RECENT_N]
    w = _W[:len(v)]
    return RECENT_W * float((v * w).sum() / w.sum()) + (1 - RECENT_W) * float(newest_first.mean())


def player_features(df, prior_df, min_prior=10):
    """One row per player-game with >= min_prior earlier games this season."""
    prior_tot = (prior_df.groupby("player_id")[["fg2m", "fg2a", "fg3m", "fg3a", "ftm", "fta", "pts", "min"]]
                 .sum() if prior_df is not None else None)
    prior_n = prior_df.groupby("player_id").size() if prior_df is not None else None
    out = []
    cols = ["min", "pts", "fg2a", "fg3a", "fta", "fg2m", "fg3m", "ftm"]
    for pid, g in df.sort_values("game_date").groupby("player_id"):
        a = g[cols].to_numpy(dtype=float)
        dates = g["game_date"].to_numpy()
        gid = g["game_id"].to_numpy()
        team = g["team_abbreviation"].to_numpy()
        mu_ = g["matchup"].to_numpy()
        pr = prior_tot.loc[pid] if (prior_tot is not None and pid in prior_tot.index) else None
        for i in range(min_prior, len(g)):
            past = a[:i][::-1]                      # newest first
            mins = past[:, 0]
            m10 = mins[:RECENT_N].mean()
            if m10 <= 0:
                continue
            row = {"player_id": pid, "game_id": gid[i], "game_date": dates[i], "team": team[i],
                   "matchup": mu_[i], "n_prior": i,
                   "proj_min": _blend(mins), "min_sd10": float(mins[:RECENT_N].std()),
                   "act_min": a[i, 0], "act_pts": a[i, 1],
                   "act_fg2a": a[i, 2], "act_fg3a": a[i, 3], "act_fta": a[i, 4],
                   "act_fg2m": a[i, 5], "act_fg3m": a[i, 6], "act_ftm": a[i, 7]}
            for j, k in enumerate(["pts", "fg2a", "fg3a", "fta"], start=1):
                row[f"r_{k}"] = _blend(past[:, j]) / m10
            row["r_fg3m"] = _blend(past[:, 6]) / m10
            row["sd20_pts"] = float(past[:20, 1].std())
            row["sd20_fg3m"] = float(past[:20, 6].std())
            row["med10_fg3m"] = float(np.median(past[:RECENT_N, 6]))
            row["cur_fg2m"], row["cur_fg2a"] = past[:, 5].sum(), past[:, 2].sum()
            row["cur_fg3m"], row["cur_fg3a"] = past[:, 6].sum(), past[:, 3].sum()
            row["cur_ftm"], row["cur_fta"] = past[:, 7].sum(), past[:, 4].sum()
            row["cur_pts"], row["cur_min"] = past[:, 1].sum(), mins.sum()
            row["med10_pts"] = float(np.median(past[:RECENT_N, 1]))
            for k in ("fg2m", "fg2a", "fg3m", "fg3a", "ftm", "fta", "pts", "min"):
                row[f"ls_{k}"] = float(pr[k]) if pr is not None else 0.0
            row["ls_games"] = int(prior_n.loc[pid]) if (pr is not None) else 0
            out.append(row)
    return pd.DataFrame(out)


def team_allowed(df):
    """Per team-game allowed totals and possessions from the player log."""
    tg = df.groupby(["game_id", "team_abbreviation", "game_date"])[
        ["pts", "fga", "fg2a", "fg3a", "fta", "fg2m", "fg3m", "ftm", "oreb", "tov"]].sum().reset_index()
    tg["poss"] = tg["fga"] + 0.44 * tg["fta"] - tg["oreb"] + tg["tov"]
    opp = tg.rename(columns={c: f"o_{c}" for c in tg.columns if c not in ("game_id",)})
    m = tg.merge(opp, on="game_id")
    m = m[m["team_abbreviation"] != m["o_team_abbreviation"]]
    m["game_poss"] = (m["poss"] + m["o_poss"]) / 2.0
    # what THIS team allowed = what the opponent recorded
    return m[["game_id", "game_date", "team_abbreviation", "game_poss", "o_pts", "o_fg2a", "o_fg3a",
              "o_fta", "o_fg2m", "o_fg3m", "o_ftm"]].rename(columns={"team_abbreviation": "team"})


def monthly_defence(allowed):
    """{month_start: {team: {metric: rank}}} from games strictly before each month."""
    out = {}
    months = pd.date_range(allowed["game_date"].min().normalize().replace(day=1),
                           allowed["game_date"].max() + pd.offsets.MonthBegin(1), freq="MS")
    for ms in months:
        prior = allowed[allowed["game_date"] < ms]
        if prior["game_id"].nunique() < 150:
            continue
        g = prior.groupby("team").sum(numeric_only=True)
        g = g[prior.groupby("team").size() >= 10]
        if len(g) < 30:
            continue
        t = pd.DataFrame(index=g.index)
        for k in ("pts", "fg2a", "fg3a", "fta", "fg3m"):
            t[f"{k}_p100"] = g[f"o_{k}"] / g["game_poss"] * 100
        t["fg2pct"] = g["o_fg2m"] / g["o_fg2a"]
        t["fg3pct"] = g["o_fg3m"] / g["o_fg3a"]
        ranks = {c: t[c].rank(method="first").astype(int).to_dict() for c in t.columns}
        out[ms] = {tm: {c: ranks[c][tm] for c in t.columns} for tm in t.index}
    return out


_BANDS = [(1, 5, -0.10, -0.06), (6, 10, -0.05, -0.03), (11, 20, 0.0, 0.0),
          (21, 25, 0.03, 0.05), (26, 30, 0.06, 0.10)]


def rank_adjust(rank):
    r = max(1, min(30, int(rank)))
    for lo, hi, a, b in _BANDS:
        if lo <= r <= hi:
            return a if hi == lo else a + (b - a) * (r - lo) / (hi - lo)
    return 0.0


def opponent_of(matchup):
    m = str(matchup)
    if " @ " in m:
        return m.split(" @ ", 1)[1].strip()
    if " vs. " in m:
        return m.split(" vs. ", 1)[1].strip()
    return ""
