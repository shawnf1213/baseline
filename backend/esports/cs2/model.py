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

MODEL_VERSION = "cs2-2026.11.23-skeleton"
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
def _nb_pmf_vec(mu: float, dispersion: float, max_k: int) -> list:
    from core.odds import nb_pmf          # the shared count distribution (rule 6: reuse core)
    return [nb_pmf(k, mu, dispersion) for k in range(max_k + 1)]


def kills_pmf_map(kpr_win: float, kpr_loss: float, scen: list, dispersion: float,
                  max_k: int = MAX_K_MAP) -> list:
    """Mixture over scorelines of NB(rounds × KPR on that result)."""
    pmf = [0.0] * (max_k + 1)
    for a, b, pr in scen:
        if pr <= 1e-12:
            continue
        mu = (a + b) * (kpr_win if a > b else kpr_loss)
        vec = _nb_pmf_vec(mu, dispersion, max_k)
        for k, v in enumerate(vec):
            pmf[k] += pr * v
    return pmf


def convolve(x: list, y: list) -> list:
    out = [0.0] * (len(x) + len(y) - 1)
    for i, a in enumerate(x):
        if a == 0.0:
            continue
        for j, b in enumerate(y):
            out[i + j] += a * b
    return out


def thin(pmf: list, h: float) -> list:
    """Binomial thinning: P(H = j) = Σ_k P(K = k) C(k, j) h^j (1-h)^(k-j)."""
    h = min(1.0, max(0.0, float(h)))
    out = [0.0] * len(pmf)
    for k, pk in enumerate(pmf):
        if pk == 0.0:
            continue
        for j in range(k + 1):
            out[j] += pk * math.comb(k, j) * h ** j * (1.0 - h) ** (k - j)
    return out


def line_probs(pmf: list, line: float) -> dict:
    """P(over) / P(under) / P(push) at a line, plus the settled P(over)."""
    over = sum(p for k, p in enumerate(pmf) if k > line)
    push = pmf[int(line)] if float(line).is_integer() and int(line) < len(pmf) else 0.0
    tot = sum(pmf) or 1.0
    over, push = over / tot, push / tot
    under = max(0.0, 1.0 - over - push)
    settled = over / (1.0 - push) if push < 1.0 else 0.5
    return {"p_over": over, "p_under": under, "p_push": push, "p_over_settled": settled}


# ── the projection ───────────────────────────────────────────────────────────
def _result_kprs(kpr_eff: float, win_share: float, win_ratio: float, loss_ratio: float):
    """Split a player's average KPR into won-map and lost-map rates whose mix
    at his own historical win share returns the average."""
    w = min(0.95, max(0.05, win_share if win_share is not None else 0.5))
    denom = w * win_ratio + (1.0 - w) * loss_ratio
    if denom <= 0:
        return kpr_eff, kpr_eff
    return kpr_eff * win_ratio / denom, kpr_eff * loss_ratio / denom


def project(profile: dict, market: str, line: float, *, team_rank, opp_rank, refs: dict,
            map_probs: dict = None, dispersion: float = None, form_weight: float = FORM_W) -> dict:
    """Mean and line probabilities for one player-market-line. `profile` is
    stats.player_profile; `refs` is stats.league_refs (optionally with
    refs["by_role"][label] = {"win_ratio", "loss_ratio"})."""
    if market not in stats.MARKET_STAT:
        raise ValueError(f"unknown CS2 market {market!r}")
    stat, nums = stats.MARKET_STAT[market]
    kpr_avg = profile.get("kpr") or refs.get("kpr") or 0.67
    form = profile.get("form") or {}
    kpr_eff = kpr_avg
    if form.get("kpr") and (form.get("n") or 0) >= 5:
        kpr_eff = (1 - form_weight) * kpr_avg + form_weight * stats.shrink(form["kpr"], form["n"], kpr_avg)
    opp_f = stats.opponent_factor(opp_rank, profile.get("ref_rank"))
    role = (profile.get("role") or {}).get("label") or "rifler"
    rr = ((refs.get("by_role") or {}).get(role) or {})
    win_ratio = rr.get("win_ratio") or refs.get("win_ratio") or 1.09
    loss_ratio = rr.get("loss_ratio") or refs.get("loss_ratio") or 0.91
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
    tot = sum(pmf) or 1.0
    mean = sum(k * p for k, p in enumerate(pmf)) / tot
    lp = line_probs(pmf, line)
    return {
        "market": market, "line": float(line), "mean": round(mean, 3),
        **{k: round(v, 4) for k, v in lp.items()},
        "lean": "OVER" if lp["p_over_settled"] >= 0.5 else "UNDER",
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
    """Fetch CS2 lines through the books layer, join them to bo3 players,
    project every line the store can support, and log the projections in
    SHADOW. Returns a report; never posts, never raises."""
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
