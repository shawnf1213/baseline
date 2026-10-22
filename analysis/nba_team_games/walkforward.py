"""Walk-forward of backend/nba/games.py over 2025-26 (operator, 2026-10-22:
/nbaspread and /nbamoneyline). Every game is priced from the games BEFORE its
date, this season blended with 2024-25 exactly as the live table is built, and
the three constants are fitted on those out-of-time predictions:

    HCA     points to the home side             (the regression's intercept)
    SHRINK  share of a rating difference that survives into the next game
    SD      the residual standard deviation of the final margin

OUT OF FOLD. The constants are fitted on alternate ISO weeks and scored on the
other weeks, both ways round, so every reported Brier / log loss / calibration
row is a game whose constants never saw it (the ratings themselves never see
the game either — they are built from earlier dates). A plain time split (fit
before 2026-02-01, score after) is printed too; it under-states the second
half because a first-half SHRINK is fitted mostly on thin early ratings.

VARIANTS. "plain" is the shipped design. "opp-adj" iterates opponent- and
venue-adjusted ratings; "additive" crosses the ratings additively. Neither
measurably beat plain (2026-10-22 run: log loss 0.5683 / 0.5695 vs 0.5693 on
the time split), so plain ships. Phase-dependent constants (before / after 30
games) were also tried: early-season out-of-fold Brier 0.2136 vs 0.2141 — no
measurable gain, so one set.

2024-25 has no cached TEAM log, so its team-games are summed from the cached
PLAYER log: points, FGA, FTA and OREB match the team log exactly (checked on
2025-26, 2,460 of 2,460 team-games); turnovers miss the team turnovers, so the
2025-26 mean gap (+0.715 a game) is added back.

    python analysis/nba_team_games/walkforward.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "backend"))

import numpy as np          # noqa: E402
import pandas as pd         # noqa: E402

from nba import games as G  # noqa: E402

CACHE = os.path.join(HERE, "..", "..", "backend", "nba", "_cache")
SPLIT = pd.Timestamp("2026-02-01")
TOV_GAP = 0.715


def load_frames():
    cur = pd.read_parquet(os.path.join(CACHE, "team_game_logs_2026.parquet"))
    p = pd.read_parquet(os.path.join(CACHE, "player_game_logs_2025.parquet"))
    keys = ["game_id", "team_abbreviation", "matchup", "game_date"]
    prior = p.groupby(keys, as_index=False)[["pts", "fga", "fta", "oreb", "tov"]].sum()
    prior["tov"] = prior["tov"] + TOV_GAP
    return cur, prior


# ── variants ────────────────────────────────────────────────────────────────
def build_plain(hist, prior_rows):
    return G.ratings(hist, prior_rows)


def _league(table):
    teams = [v for k, v in table.items() if not k.startswith("_")]
    return {"rating": sum((v["ortg"] + v["drtg"]) / 2 for v in teams) / len(teams),
            "pace": sum(v["pace"] for v in teams) / len(teams)}


def _adjust_once(rows, t, hca):
    """One pass of opponent- and venue-adjusted per-100 ratings against table t."""
    lg = t["_league"]["rating"]
    acc = {}
    for r in rows:
        o = t.get(r["opp"])
        if not o:
            continue
        s = 1.0 if r["home"] else -1.0 if r["home"] is False else 0.0
        f100 = 100.0 * (r["pts"] - s * hca / 2.0) / r["poss"]
        a100 = 100.0 * (r["opp_pts"] + s * hca / 2.0) / r["poss"]
        a = acc.setdefault(r["team"], [0.0, 0.0, 0.0, 0])
        a[0] += (f100 - (o["drtg"] - lg)) * r["poss"]
        a[1] += (a100 - (o["ortg"] - lg)) * r["poss"]
        a[2] += r["poss"]
        a[3] += 1
    return {tm: {"games": a[3], "ortg": a[0] / a[2], "drtg": a[1] / a[2], "pace": a[2] / a[3]}
            for tm, a in acc.items()}


def _blend(cur, prior):
    """games.ratings' blend rule, on precomputed per-team figures."""
    table = {}
    for tm in set(cur) | set(prior):
        c, p = cur.get(tm), prior.get(tm)
        n = int((c or {}).get("games") or 0)
        if c and (not p or n >= G.BLEND_UNTIL_TEAM_GAMES):
            table[tm] = dict(c)
        elif p:
            w = G.PRIOR_TEAM_GAMES
            v = {k: ((n * c[k] if c else 0.0) + w * p[k]) / (n + w) for k in ("ortg", "drtg", "pace")}
            v["games"] = n
            table[tm] = v
    table["_league"] = _league(table)
    return table


_PRIOR_ADJ = {}


def build_opp_adj(hist, prior_rows, iters=8, hca=1.75):
    key = id(prior_rows)
    if key not in _PRIOR_ADJ:
        t = G.ratings(prior_rows)
        for _ in range(iters):
            t = _adjust_once(prior_rows, t, hca)
            t["_league"] = _league(t)
        _PRIOR_ADJ[key] = {k: v for k, v in t.items() if not k.startswith("_")}
    prior_adj = _PRIOR_ADJ[key]
    t = _blend({}, prior_adj) if not hist else G.ratings(hist, prior_rows)
    for _ in range(iters if hist else 0):
        t = _blend(_adjust_once(hist, t, hca), prior_adj)
    return t


def raw_additive(tbl, a, b):
    A, B, lg = tbl[a], tbl[b], tbl["_league"]
    pace = A["pace"] + B["pace"] - lg["pace"]
    return (pace * (A["ortg"] + B["drtg"] - lg["rating"]) / 100.0
            - pace * (B["ortg"] + A["drtg"] - lg["rating"]) / 100.0)


def walk(cur_rows, prior_rows, build, cross="mult"):
    """[(date, home, away, X, y, n_home, n_away)] — X the unshrunk neutral margin
    (home minus away) from the games before the date, y the final margin."""
    by_date = {}
    for r in cur_rows:
        if r["home"] is True:
            by_date.setdefault(r["date"], []).append(r)
    out, hist = [], []
    rows_sorted = sorted(cur_rows, key=lambda r: r["date"])
    i = 0
    for d in sorted(by_date):
        while i < len(rows_sorted) and rows_sorted[i]["date"] < d:
            hist.append(rows_sorted[i])
            i += 1
        tbl = build(hist, prior_rows)
        if not tbl:
            continue
        for r in by_date[d]:
            h, a = r["team"], r["opp"]
            if h not in tbl or a not in tbl:
                continue
            X = (G.neutral_margin(tbl, h, a)["raw"] if cross == "mult" else raw_additive(tbl, h, a))
            out.append((d, h, a, X, r["pts"] - r["opp_pts"],
                        tbl[h].get("games", 0), tbl[a].get("games", 0)))
    return out


# ── fitting and scoring ─────────────────────────────────────────────────────
def arrays(P):
    return (np.array([p[3] for p in P]), np.array([p[4] for p in P], float),
            np.array([min(p[5], p[6]) for p in P]),
            np.array([p[0].isocalendar()[1] for p in P]),
            np.array([p[0] for p in P]))


def fit(X, y):
    A = np.column_stack([X, np.ones(len(X))])
    (s, h), *_ = np.linalg.lstsq(A, y, rcond=None)
    return float(s), float(h), float(np.sqrt(np.mean((y - (s * X + h)) ** 2)))


def out_of_fold(X, y, wk):
    """mu and sd for every game from constants fitted on the OTHER weeks."""
    mu, sd = np.zeros(len(X)), np.zeros(len(X))
    folds = []
    for tr in (wk % 2 == 0, wk % 2 == 1):
        s, h, d = fit(X[tr], y[tr])
        mu[~tr], sd[~tr] = s * X[~tr] + h, d
        folds.append((s, h, d))
    return mu, sd, folds


def metrics(mu, sd, y):
    pw = np.array([G.p_win(m, d) for m, d in zip(mu, sd)])
    w = (y > 0).astype(float)
    return {"n": len(y), "mae": float(np.mean(np.abs(y - mu))),
            "rmse": float(np.sqrt(np.mean((y - mu) ** 2))),
            "brier": float(np.mean((pw - w) ** 2)),
            "logloss": float(-np.mean(w * np.log(pw) + (1 - w) * np.log(1 - pw))),
            "pw": pw, "win": w}


def main():
    cur_df, prior_df = load_frames()
    cur, prior = G.team_games(cur_df), G.team_games(prior_df)
    hy = np.array([r["pts"] - r["opp_pts"] for r in cur if r["home"] is True], float)
    print(f"2025-26: {len(cur) // 2} games | 2024-25 (from player logs): {len(prior) // 2} games")
    print(f"2025-26 raw home margin {hy.mean():+.2f}, home won {np.mean(hy > 0) * 100:.1f}%")

    for name, build, cross in (("plain", build_plain, "mult"), ("additive", build_plain, "add"),
                               ("opp-adj", build_opp_adj, "mult")):
        P = walk(cur, prior, build, cross)
        X, y, nmin, wk, dates = arrays(P)
        s, h, sd = fit(X, y)
        mu, sdv, folds = out_of_fold(X, y, wk)
        m = metrics(mu, sdv, y)
        # The baseline: home court alone, out of fold — the training weeks'
        # mean home margin and its spread.
        ho_mu, ho_sd = np.zeros(len(y)), np.zeros(len(y))
        for trw in (wk % 2 == 0, wk % 2 == 1):
            ho_mu[~trw] = y[trw].mean()
            ho_sd[~trw] = y[trw].std()
        ho = metrics(ho_mu, ho_sd, y)
        tr, te = dates < SPLIT, dates >= SPLIT
        s1, h1, sd1 = fit(X[tr], y[tr])
        mt = metrics(s1 * X[te] + h1, np.full(te.sum(), sd1), y[te])
        print(f"\n== {name} == fitted on all {len(P)} games: SHRINK {s:.3f}  HCA {h:+.2f}  SD {sd:.2f}")
        print(f"   out of fold (alternate weeks): MAE {m['mae']:.2f}  RMSE {m['rmse']:.2f}  "
              f"Brier {m['brier']:.4f}  log loss {m['logloss']:.4f}   | home court only: "
              f"Brier {ho['brier']:.4f}  log loss {ho['logloss']:.4f}")
        print(f"   time split (fit < Feb 1: SHRINK {s1:.3f} HCA {h1:+.2f} SD {sd1:.2f}; "
              f"scored n={te.sum()}): MAE {mt['mae']:.2f}  Brier {mt['brier']:.4f}  log loss {mt['logloss']:.4f}")
        if name == "plain":
            keep = (P, X, y, nmin, wk, s, h, sd, mu, sdv, m)

    P, X, y, nmin, wk, s, h, sd, mu, sdv, m = keep
    print("\nplain — out-of-fold residual by the fewer games either side had played this season:")
    res = y - mu
    for lo, hi in ((0, 10), (10, 20), (20, 30), (30, 50), (50, 99)):
        k = (nmin >= lo) & (nmin < hi)
        print(f"   {lo:>2}-{hi - 1:<2} games: n={int(k.sum()):>4}  SD {np.sqrt(np.mean(res[k] ** 2)):.2f}"
              f"  bias {np.mean(res[k]):+.2f}  MAE {np.mean(np.abs(res[k])):.2f}")

    print("\nplain — P(home win) by decile, out of fold (predicted vs observed %):")
    q = pd.qcut(m["pw"], 10, labels=False, duplicates="drop")
    for k in sorted(set(q)):
        sel = q == k
        print(f"   {m['pw'][sel].min():.2f}-{m['pw'][sel].max():.2f}  n={int(sel.sum()):>4}  "
              f"predicted {m['pw'][sel].mean() * 100:5.1f}  observed {m['win'][sel].mean() * 100:5.1f}")

    print("\nplain — spread cover, out of fold, at lines set off the model's own margin "
          "(half points: no pushes):")
    for off in (-6.0, -3.0, 0.0, 3.0, 6.0):
        line = np.floor(mu + off) + 0.5             # the margin the home side must beat
        pc = np.array([G.cover(a, -L, d)["p_cover"] for a, L, d in zip(mu, line, sdv)])
        hit = (y > line).astype(float)
        print(f"   line = model {off:+.0f}: predicted {pc.mean() * 100:5.1f}%  observed {hit.mean() * 100:5.1f}%"
              f"  Brier {np.mean((pc - hit) ** 2):.4f}")
    print("\nplain — whole-number lines (pushes): model margin rounded to a whole point")
    line = np.round(mu)
    c = [G.cover(a, -L, d) for a, L, d in zip(mu, line, sdv)]
    pp = np.array([x["p_push"] for x in c])
    print(f"   predicted push {pp.mean() * 100:.1f}%  observed {np.mean(y == line) * 100:.1f}%  (n={len(y)})")

    print(f"\nSHIP: NBA_GAME_SHRINK {s:.3f}  NBA_GAME_HCA {h:.2f}  NBA_GAME_SD {sd:.2f}")


if __name__ == "__main__":
    main()
