"""
CS2 kills / headshots model — SKELETON, SHADOW ONLY (NORTH_STAR rule 4).

THE SHAPE (docs/revamp/PLAN.md; operator requirements 2026-11-09):

    kills on maps 1-2 = sum over the two maps of  rounds × KPR(player, map,
                                                  opponent strength, role, result)

ROUNDS COME FROM MATCH CLOSENESS, AS A SCENARIO MIXTURE — copied in spirit
from tennis's ptgw_scenario_mixture (src/calculations/props.py): there, the
match-win probability fixes the probabilities of four set scorelines and the
prop is priced as a probability-weighted mixture of per-scenario
distributions, never as one mean (rule 5: a bimodal count priced on its mean
misprices). Here:

  1. P(team wins a map) from the rank gap        stats.p_map_win
  2. the per-round win chance q that gives it     q_for_pmap (MR12 race)
  3. every final scoreline and its probability    map_scorelines(q):
        regulation 13-0 … 13-11 / 0-13 … 11-13 (first to 13, MR12),
        12-12 -> overtime blocks of MR3 (first to 4 of 6: 16-12 … 16-14,
        then 19-15 …), truncated after MAX_OT blocks
  4. per scenario, kills ~ NB(mean = rounds × KPR_result, dispersion d)
     where KPR_result is the player's rate on a WON or a LOST map (role-
     aware win/loss ratios when the store has enough rows per role)
  5. per map slot, the pmf is mixed over the maps likely to be played
     (stats.likely_maps) with the player's shrunk per-map KPR
  6. maps 1-2 = the two slots convolved; headshots = binomial thinning of
     the kills pmf by the player's (shrunk) HS%.

Returns the mean, P(over), P(under) and P(push) at a line. The push is kept
separate and the side priced on settled outcomes, the tennis rule.

KNOWN SIMPLIFICATIONS, LOGGED HERE SO NOBODY MISTAKES THEM FOR FINDINGS:
  - q is one number per map: CT/T side and economy swings are ignored;
  - the two map slots are independent and drawn from the same map mix (a
    veto never repeats a map in reality);
  - AWP role absent from the data (stats.role_proxy) — no AWP adjustment;
  - BETA_MAP / ALPHA_OPP / dispersion are first guesses, to be fitted on
    the store before anything leaves shadow.
"""
from __future__ import annotations

import datetime as _dt
import logging
import math

from . import stats

log = logging.getLogger("baseline.esports.cs2.model")

# v1 (FREEZE_LOG 108): strength from a walk-forward map Elo (stats.EloBook), the
# fair line = the median, calibrated confidence; backtested walk-forward on the
# store (esports/cs2/backtest.py). The 11/23 skeleton rows stay under their own
# version in cs2_shadow and are never pooled with these.
MODEL_VERSION = "cs2-2026.11.24-v1"
WIN_TO = 13           # MR12: first to 13
OT_TO = 4             # MR3 overtime: first to 4 of 6
MAX_OT = 4
FORM_W = 0.25         # weight of the last-10-maps KPR in the effective rate
DEFAULT_DISPERSION = 1.35
MAX_K_MAP = 70


# ── scorelines ───────────────────────────────────────────────────────────────
def map_scorelines(q: float, max_ot: int = MAX_OT) -> list:
    """[(team_rounds, opp_rounds, prob)] for one map at per-round win chance q."""
    q = min(0.999, max(0.001, float(q)))
    p = 1.0 - q
    out = []
    for k in range(0, WIN_TO - 1):                       # 13-0 … 13-11 and mirrors
        c = math.comb(WIN_TO - 1 + k, k)
        out.append((WIN_TO, k, c * q ** WIN_TO * p ** k))
        out.append((k, WIN_TO, c * p ** WIN_TO * q ** k))
    tie = math.comb(2 * (WIN_TO - 1), WIN_TO - 1) * q ** (WIN_TO - 1) * p ** (WIN_TO - 1)
    base = WIN_TO - 1                                    # 12-12
    for n in range(1, max_ot + 1):
        for j in range(0, OT_TO - 1):                    # 4-0 … 4-2 within the block
            c = math.comb(OT_TO - 1 + j, j)
            out.append((base + OT_TO, base + j, tie * c * q ** OT_TO * p ** j))
            out.append((base + j, base + OT_TO, tie * c * p ** OT_TO * q ** j))
        tie *= math.comb(2 * (OT_TO - 1), OT_TO - 1) * q ** (OT_TO - 1) * p ** (OT_TO - 1)
        base += OT_TO - 1                                # 15-15, 18-18, …
    if tie > 0:                                          # residual endless-OT mass
        out.append((base + OT_TO, base + OT_TO - 1, tie * q))
        out.append((base + OT_TO - 1, base + OT_TO, tie * p))
    return out


def p_map_from_q(q: float) -> float:
    return sum(pr for a, b, pr in map_scorelines(q) if a > b)


def q_for_pmap(p_map: float, lo: float = 0.2, hi: float = 0.8) -> float:
    """The per-round chance that gives this map-win probability (bisection;
    p_map_from_q is increasing in q)."""
    target = min(0.995, max(0.005, float(p_map)))
    a, b = lo, hi
    if p_map_from_q(a) > target:
        return a
    if p_map_from_q(b) < target:
        return b
    for _ in range(60):
        m = 0.5 * (a + b)
        if p_map_from_q(m) < target:
            a = m
        else:
            b = m
    return 0.5 * (a + b)


def expected_rounds(scen: list) -> float:
    return sum((a + b) * pr for a, b, pr in scen)


# ── count distributions ──────────────────────────────────────────────────────
# The same negative binomial as core.odds.nb_pmf (mean, variance/mean ratio;
# Poisson at dispersion <= 1 — rule 6: one count distribution), computed for a
# whole vector of means at once by its recurrence, in numpy. A walk-forward
# backtest prices tens of thousands of lines; the per-k Python loop made each
# projection ~0.1 s. Identical numbers (tests pin it against core.odds).
def _nb_matrix(mus, dispersion: float, max_k: int):
    """Rows: the NB pmf over 0..max_k for each mean in `mus` (numpy array)."""
    import numpy as np
    mus = np.maximum(np.asarray(mus, dtype=float), 0.0)
    out = np.empty((len(mus), max_k + 1))
    if dispersion <= 1.0:
        out[:, 0] = np.exp(-mus)
        for k in range(1, max_k + 1):
            out[:, k] = out[:, k - 1] * mus / k
        return out
    r = mus / (dispersion - 1.0)
    q = (dispersion - 1.0) / dispersion          # 1 − p, with p = r / (r + mu) = 1 / dispersion
    out[:, 0] = (1.0 / dispersion) ** r
    for k in range(1, max_k + 1):
        out[:, k] = out[:, k - 1] * (k - 1 + r) / k * q
    return out


def _nb_pmf_vec(mu: float, dispersion: float, max_k: int) -> list:
    return list(_nb_matrix([mu], dispersion, max_k)[0])


def kills_pmf_map(kpr_win: float, kpr_loss: float, scen: list, dispersion: float,
                  max_k: int = MAX_K_MAP) -> list:
    """Mixture over scorelines of NB(rounds × KPR on that result)."""
    import numpy as np
    sc = [(a, b, pr) for a, b, pr in scen if pr > 1e-12]
    if not sc:
        return [0.0] * (max_k + 1)
    mus = [(a + b) * (kpr_win if a > b else kpr_loss) for a, b, _ in sc]
    w = np.array([pr for _, _, pr in sc])
    return list(w @ _nb_matrix(mus, dispersion, max_k))


def convolve(x: list, y: list) -> list:
    import numpy as np
    return list(np.convolve(np.asarray(x, dtype=float), np.asarray(y, dtype=float)))


def thin(pmf: list, h: float) -> list:
    """Binomial thinning: P(H = j) = Σ_k P(K = k) C(k, j) h^j (1-h)^(k-j)."""
    import numpy as np
    h = min(1.0, max(0.0, float(h)))
    p = np.asarray(pmf, dtype=float)
    n = len(p)
    out = np.zeros(n)
    # row k of the binomial(k, h) pmf by recurrence over j, accumulated
    for k in range(n):
        pk = p[k]
        if pk == 0.0:
            continue
        row = np.empty(k + 1)
        row[0] = (1.0 - h) ** k
        if h >= 1.0:
            row[:] = 0.0
            row[k] = 1.0
        else:
            ratio = h / (1.0 - h)
            for j in range(1, k + 1):
                row[j] = row[j - 1] * (k - j + 1) / j * ratio
        out[: k + 1] += pk * row
    return list(out)


def fair_line(pmf: list) -> float:
    """The median as a continuous number: the line at which the over and the
    under are equally likely (the NBA's published projection is the same
    coin-flip point). For a count, the mass at the median integer is spread
    over [k − ½, k + ½]; with this definition a half-point line below it is an
    OVER and above it an UNDER, and on a whole-number line the side with the
    larger settled probability agrees with it too."""
    tot = sum(pmf) or 1.0
    cdf = 0.0
    for k, p in enumerate(pmf):
        p = p / tot
        if cdf + p >= 0.5:
            return (k - 0.5 + (0.5 - cdf) / p) if p > 0 else float(k)
        cdf += p
    return float(len(pmf) - 1)


def line_probs(pmf: list, line: float) -> dict:
    """P(over) / P(under) / P(push) at a line, plus the settled P(over)."""
    over = sum(p for k, p in enumerate(pmf) if k > line)
    push = pmf[int(line)] if float(line).is_integer() and int(line) < len(pmf) else 0.0
    tot = sum(pmf) or 1.0
    over, push = over / tot, push / tot
    under = max(0.0, 1.0 - over - push)
    settled = over / (1.0 - push) if push < 1.0 else 0.5
    return {"p_over": over, "p_under": under, "p_push": push, "p_over_settled": settled}


# ── calibration of the posted chance ─────────────────────────────────────────
# The confidence shown is the CALIBRATED chance of the lean, fitted on the
# backtest's earlier months and checked on its held-out last month (the NBA's
# 11/03 rule: "Recalibrate confidence so it matches actual hit rates"). A
# logistic map on the logit of the model's P(lean): P = σ(a + b·logit(p)).
# Identity until a backtest has fitted it; the fitted values are written here
# by hand from analysis/cs2_backtest/metrics.json, never at runtime.
#
# v1: fitted on the walk-forward rows of the most recent 28 days (10/27–11/24;
# the store began 8/26, and September's thin histories made the model more
# overconfident than it is on today's fuller ones — a calibration fitted on
# them over-corrected the later weeks). The 28-day rule held on the held-out
# 11/03–11/24 and on 10/13–11/03 for the two map-1 markets; it did NOT hold
# for maps 1-2, which therefore stay off (service.LIVE_MARKETS).
CALIB = {
    "kills_m1": {"a": 0.0561, "b": 0.7445},
    "hs_m1": {"a": 0.0080, "b": 0.8878},
}


def calibrated(p: float, cal: dict = None) -> float:
    p = min(0.999, max(0.001, float(p)))
    if not cal:
        return p
    x = math.log(p / (1.0 - p))
    z = float(cal.get("a", 0.0)) + float(cal.get("b", 1.0)) * x
    return 1.0 / (1.0 + math.exp(-z))


# ── the projection ───────────────────────────────────────────────────────────
def _result_kprs(kpr_eff: float, win_share: float, win_ratio: float, loss_ratio: float):
    """Split a player's average KPR into won-map and lost-map rates whose mix
    at his own historical win share returns the average."""
    w = min(0.95, max(0.05, win_share if win_share is not None else 0.5))
    denom = w * win_ratio + (1.0 - w) * loss_ratio
    if denom <= 0:
        return kpr_eff, kpr_eff
    return kpr_eff * win_ratio / denom, kpr_eff * loss_ratio / denom


def project(profile: dict, market: str, line: float, *, team_rank=None, opp_rank=None, refs: dict,
            map_probs: dict = None, dispersion: float = None, form_weight: float = FORM_W,
            p_map: float = None, opp_factor: float = None, calib: dict = None) -> dict:
    """Mean and line probabilities for one player-market-line. `profile` is
    stats.player_profile; `refs` is stats.league_refs (optionally with
    refs["by_role"][label] = {"win_ratio", "loss_ratio"}).

    Strength comes either from ranks (team_rank / opp_rank, the 11/23 shape) or,
    as production and the backtest now use it, directly: `p_map` (the Elo
    map-win chance) and `opp_factor` (stats.opponent_factor_elo).
    `calib` = {"a", "b"} recalibrates P(lean) on the logit scale (CALIB)."""
    if market not in stats.MARKET_STAT:
        raise ValueError(f"unknown CS2 market {market!r}")
    stat, nums = stats.MARKET_STAT[market]
    kpr_avg = profile.get("kpr") or refs.get("kpr") or 0.67
    form = profile.get("form") or {}
    kpr_eff = kpr_avg
    if form.get("kpr") and (form.get("n") or 0) >= 5:
        kpr_eff = (1 - form_weight) * kpr_avg + form_weight * stats.shrink(form["kpr"], form["n"], kpr_avg)
    opp_f = opp_factor if opp_factor is not None else stats.opponent_factor(opp_rank, profile.get("ref_rank"))
    role = (profile.get("role") or {}).get("label") or "rifler"
    rr = ((refs.get("by_role") or {}).get(role) or {})
    win_ratio = rr.get("win_ratio") or refs.get("win_ratio") or 1.09
    loss_ratio = rr.get("loss_ratio") or refs.get("loss_ratio") or 0.91
    if p_map is None:
        p_map = stats.p_map_win(team_rank, opp_rank)
    q = q_for_pmap(p_map)
    scen = map_scorelines(q)
    d = dispersion or refs.get("dispersion") or DEFAULT_DISPERSION
    d = max(1.0, min(2.5, d))
    by_map = profile.get("kpr_by_map") or {}
    raw = profile.get("kpr_raw") or kpr_avg

    def slot_pmf():
        mixes = map_probs or {None: 1.0}
        pmf = [0.0] * (MAX_K_MAP + 1)
        for m, pm in mixes.items():
            mf = 1.0
            if m is not None and m in by_map and raw:
                mf = (by_map[m].get("kpr") or raw) / raw
            base = kpr_eff * mf * opp_f
            kw, kl = _result_kprs(base, profile.get("win_share"), win_ratio, loss_ratio)
            vec = kills_pmf_map(kw, kl, scen, d)
            for k, v in enumerate(vec):
                pmf[k] += pm * v
        return pmf

    one = slot_pmf()
    pmf = one
    for _ in range(len(nums) - 1):
        pmf = convolve(pmf, one)
    hs = None
    if stat == "headshots":
        hs = profile.get("hs_pct") or refs.get("hs_pct") or 0.5
        pmf = thin(pmf, hs)
    pmf = [float(x) for x in pmf]                 # plain floats out of numpy, for every caller and JSON
    tot = sum(pmf) or 1.0
    mean = sum(k * p for k, p in enumerate(pmf)) / tot
    fair = float(fair_line(pmf))
    lp = {k: float(v) for k, v in line_probs(pmf, line).items()}
    po = lp["p_over_settled"]
    # the lean and the edge come from the fair line, so they agree by
    # construction (operator 2026-10-12); fair_line's definition makes the
    # settled probability agree with it too (tests pin both)
    lean = "OVER" if (fair > float(line) or (fair == float(line) and po >= 0.5)) else "UNDER"
    p_lean = po if lean == "OVER" else 1.0 - po
    cal = calib if calib is not None else CALIB.get(market)
    conf = calibrated(p_lean, cal)
    return {
        "market": market, "line": float(line), "mean": round(mean, 3),
        "projection": round(fair, 2), "edge": round(fair - float(line), 2),
        **{k: round(v, 4) for k, v in lp.items()},
        "lean": lean, "p_lean": round(p_lean, 4), "confidence": int(round(100 * conf)),
        "model_version": MODEL_VERSION,
        "inputs": {
            "kpr_avg": round(kpr_avg, 4), "kpr_eff": round(kpr_eff, 4), "opp_factor": round(opp_f, 4),
            "role": role, "win_ratio": round(win_ratio, 4), "loss_ratio": round(loss_ratio, 4),
            "p_map": round(p_map, 4), "q_round": round(q, 4), "exp_rounds_map": round(expected_rounds(scen), 2),
            "team_rank": team_rank, "opp_rank": opp_rank, "ref_rank": profile.get("ref_rank"),
            "dispersion": round(d, 3), "hs_pct": hs, "maps_sample": profile.get("maps"),
            "map_probs": {k: round(v, 3) for k, v in (map_probs or {}).items()} or None,
        },
    }


# ── shadow ───────────────────────────────────────────────────────────────────
def _et_date(iso: str = None) -> str:
    try:
        from zoneinfo import ZoneInfo
        d = (_dt.datetime.fromisoformat(iso.replace("Z", "+00:00")) if iso
             else _dt.datetime.now(_dt.timezone.utc))
        return d.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    except Exception:  # noqa: BLE001
        return _dt.date.today().isoformat()


def shadow_row(offer: dict, proj: dict, player: dict = None, match_id=None) -> dict:
    """One cs2_shadow row from a book offer (Offer.as_dict) and its projection."""
    from src.books.schema import player_key
    return {
        "slate_date": _et_date(offer.get("start")), "book": offer.get("book"),
        "player": offer.get("player"), "player_key": offer.get("player_key") or player_key(offer.get("player")),
        "player_id": (player or {}).get("id"), "team": offer.get("team"), "opponent": offer.get("opponent"),
        "match_id": match_id, "start": offer.get("start"), "market": proj["market"], "line": proj["line"],
        "mean": proj["mean"], "p_over": proj["p_over_settled"], "p_under": round(1 - proj["p_over_settled"], 4),
        "p_push": proj["p_push"], "lean": proj["lean"], "model_version": proj["model_version"],
        "inputs": proj["inputs"],
    }


def log_shadow(rows: list) -> int:
    """Write projections to cs2_shadow. Logging only — there is no posting
    path in this package until the operator names CS2 live."""
    from . import store
    return store.log_shadow(rows)


def run_shadow(books=None, since_days: int = 180) -> dict:
    """Fetch CS2 lines through the books layer, project every line with the
    SAME path the Board and the Projections tab use (esports/cs2/service.py:
    Elo strength, calibrated confidence — FREEZE_LOG 108) and log them to
    cs2_shadow, where the esports job grades them: the CS2 record, every
    market (live or not), per model version. Never posts, never raises."""
    from . import lines, service, store
    rep = {"offers": 0, "projected": 0, "logged": 0, "skipped": {}}
    try:
        if not store.ready() and store.init() is None:
            rep["error"] = "no store"
            return rep
        offers, fetch_rep = lines.fetch_lines(books or lines.BOOKS)
        rep["books"] = fetch_rep
        rep["offers"] = len(offers)
        out = []
        for off in offers:
            pr = service.project(off.get("player"), off.get("market"), off.get("line"),
                                 team=off.get("team"), opponent=off.get("opponent"))
            if not pr or pr.get("lean") is None:
                rep["skipped"]["unpriced"] = rep["skipped"].get("unpriced", 0) + 1
                continue
            rep["projected"] += 1
            from src.books.schema import player_key
            out.append({
                "slate_date": _et_date(off.get("start")), "book": off.get("book"), "player": off.get("player"),
                "player_key": off.get("player_key") or player_key(off.get("player")),
                "player_id": pr.get("player_id"), "team": off.get("team"), "opponent": off.get("opponent"),
                "match_id": None, "start": off.get("start"), "market": off.get("market"), "line": pr["line"],
                "mean": pr["projection_mean"], "p_over": pr["p_over"], "p_under": pr["p_under"],
                "p_push": pr["p_push"], "lean": pr["lean"], "model_version": pr["model_version"],
                "inputs": dict(pr.get("drivers") or {}, projection=pr["projection"],
                               confidence=pr["confidence"], edge=pr["edge"]),
            })
        rep["logged"] = log_shadow(out)
        return rep
    except Exception as exc:  # noqa: BLE001 — rule 2
        log.exception("cs2 run_shadow failed: %s", exc)
        rep["error"] = str(exc)[:200]
        return rep


def run_shadow_skeleton(books=None, since_days: int = 180) -> dict:
    """The 11/23 rank-based shadow pass, kept for reference; not scheduled."""
    from . import lines, store
    rep = {"offers": 0, "joined": 0, "projected": 0, "logged": 0, "skipped": {}}
    try:
        if not store.ready() and store.init() is None:
            rep["error"] = "no store"
            return rep
        offers, fetch_rep = lines.fetch_lines(books or lines.BOOKS)
        rep["books"] = fetch_rep
        rep["offers"] = len(offers)
        since = (_dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=since_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        allr = store.all_player_maps(since=since)
        if not allr:
            rep["error"] = "empty store — run the backfill first"
            return rep
        refs = stats.league_refs(allr)
        teams = store.teams()
        pool = stats.active_pool(store.rows("maps", since=since, date_col="begin_at"))
        index = lines.build_index(store.players())
        out = []
        for off in offers:
            pl = lines.resolve(off.get("player"), off.get("team"), index, teams)
            if not pl:
                rep["skipped"]["unmatched"] = rep["skipped"].get("unmatched", 0) + 1
                continue
            rep["joined"] += 1
            prow = [r for r in allr if r.get("player_id") == pl["id"]]
            if len(prow) < 3:
                rep["skipped"]["thin_sample"] = rep["skipped"].get("thin_sample", 0) + 1
                continue
            prof = stats.player_profile(prow, allr, teams, refs)
            tid = prof.get("team_id")
            opp_id = lines.team_id_for(off.get("opponent"), teams)
            pa = stats.team_map_pool(store.team_maps(tid, since=since), pool) if tid else None
            pb = stats.team_map_pool(store.team_maps(opp_id, since=since), pool) if opp_id else None
            mp = stats.likely_maps(pa, pb, pool) if (pa and pb) else None
            try:
                proj = project(prof, off["market"], off["line"],
                               team_rank=stats.rank_source(tid, teams), opp_rank=stats.rank_source(opp_id, teams),
                               refs=refs, map_probs=mp)
            except Exception as exc:  # noqa: BLE001
                rep["skipped"]["model_error"] = rep["skipped"].get("model_error", 0) + 1
                log.warning("cs2 projection failed for %s: %s", off.get("player"), exc)
                continue
            rep["projected"] += 1
            out.append(shadow_row(off, proj, pl))
        rep["logged"] = log_shadow(out)
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("cs2 run_shadow failed: %s", exc)
        rep["error"] = str(exc)[:200]
    return rep
