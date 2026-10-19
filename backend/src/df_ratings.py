"""Double faults from the serve level — SHADOW model `df-serve-1` (FREEZE_LOG 32).

Operator, 2026-10-19: "Double Faults over-trust a player's long-run average
(Krueger was projected 5.7, OVER 4.5, while her last matches went 1, 3, 2).
Rebuild Double Faults from the serve-level data ... Ship it in shadow as a new
model version ... Make it live only if it wins on that test."

    DF = service points x (1 - first-serve-in %) x P(double fault | second serve)

exact on the stored statistics (DF = second serves attempted - landed on
99.98% of lines). Each rate is time-varying per player, with how fast form is
forgotten and how hard it is shrunk ESTIMATED by one-step-ahead likelihood on
2025-01 -> 2026-03 (46,843 board-level server records):
    first-serve %             half-life 90 days,  shrunk by 400 service points
    second-serve miss rate    half-life 120 days, shrunk by 160 second serves
(both interior optima). The returner's second-serve pressure (DFs induced
against each server's own expectation) and first-serve effect, venue pace,
altitude, indoor, surface and tour enter through a Poisson fit; the count is
priced as a negative binomial (alpha 0.162 with a pre-match length).

Walk-forward holdout 2026-04 -> 2026-10 (24,552 records), pre-match length:
count log-likelihood -2.092 vs the current chain -2.202, the season average
-2.146 and the last-5 average -2.165; ranked Brier 0.146 vs 0.152 / 0.150 /
0.155. Last-5 alone is WORSE than the season average — recent form needs the
estimated memory and shrinkage, not a short window.

DATA RULES (part of the model): second serves = first-serve misses (Sofascore's
own second-serve total disagrees by 1-3 on ~1% of WTA lines — kept); a line
that cannot be real is excluded — more DFs than second serves, half or more of
8+ second serves double-faulted, or no second-serve point won of 6+ (0.9% of
WTA, 1.3% of WTA 125 lines; Krueger v Preston 10/10 read 87.9% first serves and
10 DFs from 12 seconds, both players 0% on second-serve points).

This module never fetches: it replays the corpus with the statistics already
cached (src/ace_ratings._db_rows). SHADOW: nothing here moves a posted number.
"""
from __future__ import annotations

import logging
import math
import os
import threading
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("baseline.df_ratings")

MODEL = "df-serve-1"
H1, K1 = 90.0, 400.0          # first-serve-in %: half-life (days), shrinkage (service points)
H2, K2 = 120.0, 160.0         # DF per second serve: half-life, shrinkage (second serves)
HR, KR = 365.0, 15.0          # returner factors: half-life, shrinkage (expected counts)
HP, KP = 180.0, 30.0          # points per service game: half-life, shrinkage (games)
NB_ALPHA = 0.162              # count dispersion with a pre-match length
NB_ALPHA_CHAIN = 0.217        # the current chain's, for the forward test's old-model P(over)
COEF = {"const": -0.0019, "log_rq": 0.1363, "first_shift": 0.1907, "pace": -0.0396,
        "elev_km": 0.1074, "indoor": -0.1495, "clay": -0.0006, "grass": 0.0668, "wta": -0.0142}
CACHE_KEY = "df_ratings_v1"
_SURF = ("Hard", "Clay", "Grass")
_state = {"ratings": None, "last_build": None, "last_error": None, "daily": {"next_at": None}}
_lock = threading.Lock()


def _lam(h):
    return math.log(2) / (h * 86400.0)


def _dec(vals, t_then, t_now, lam):
    if not t_then:
        return list(vals)
    f = math.exp(-lam * max(0.0, t_now - t_then))
    return [v * f for v in vals]


def _stat(cs, name, i):
    v = cs.get(name)
    return v[i] if v and v[i] is not None else None


def _mus(pop, tour, surf):
    pa = pop.get((tour, "All"), [0.0, 0.0, 0.0, 0.0])
    ps = pop.get((tour, surf), [0.0, 0.0, 0.0, 0.0])
    m1a = pa[0] / pa[1] if pa[1] > 5000 else 0.62
    m1s = ps[0] / ps[1] if ps[1] > 5000 else m1a
    mqa = pa[2] / pa[3] if pa[3] > 2000 else 0.09
    mqs = ps[2] / ps[3] if ps[3] > 2000 else mqa
    return m1a, m1s, mqa, mqs


def _shrink(a, s, K, mall, ms):
    x_all = (a[0] + K * mall) / (a[1] + K)
    return (s[0] + K * x_all * (ms / mall)) / (s[1] + K)


def _rf(a, s):
    f_all = (a[0] + KR) / (a[1] + KR)
    return (s[0] + KR * f_all) / (s[1] + KR)


def replay(rows) -> dict:
    """The study's walk, exactly (scratchpad df_phase_b.py, per-side variant)."""
    l1, l2, lr, lp = _lam(H1), _lam(H2), _lam(HR), _lam(HP)
    P1, Q, RQ, R1, PPS = {}, {}, {}, {}, {}          # key -> [a, b, t]
    pop: dict = {}
    names: dict = {}
    n_sides = n_excl = 0
    z = [0.0, 0.0]

    def get(store, key, now, lam):
        v = store.get(key)
        return _dec(v[:2], v[2], now, lam) if v else list(z)

    def add(store, key, now, lam, x, y):
        cur = get(store, key, now, lam)
        store[key] = [cur[0] + x, cur[1] + y, now]
    for (eid, ts, tour, surf, sc, hid, aid, hn, an, cs) in rows:
        if not cs or sc != 100 or surf not in _SURF or tour not in ("ATP", "WTA"):
            continue
        names[hid], names[aid] = hn, an
        for si, S, R in ((0, hid, aid), (2, aid, hid)):
            F1, SP = _stat(cs, "first serve", si), _stat(cs, "first serve", si + 1)
            DF, SG = _stat(cs, "double faults", si), _stat(cs, "service games played", si)
            if None in (F1, SP, DF) or SP < 15 or not SG:
                continue
            S2 = SP - F1
            w2, n2 = _stat(cs, "second serve points", si), _stat(cs, "second serve points", si + 1)
            if S2 <= 0 or DF > S2 or (S2 >= 8 and DF / S2 > 0.5) or (w2 == 0 and (n2 or 0) >= 6):
                n_excl += 1
                continue
            n_sides += 1
            m1a, m1s, mqa, mqs = _mus(pop, tour, surf)
            p1 = min(0.95, max(0.30, _shrink(get(P1, (S, "All"), ts, l1), get(P1, (S, surf), ts, l1),
                                            K1, m1a, m1s)))
            q = min(0.5, max(0.005, _shrink(get(Q, (S, "All"), ts, l2), get(Q, (S, surf), ts, l2),
                                           K2, mqa, mqs)))
            for k in ((S, "All"), (S, surf)):
                add(P1, k, ts, l1, F1, SP)
                add(Q, k, ts, l2, DF, S2)
            for k in ((R, "All"), (R, surf)):
                add(RQ, k, ts, lr, DF, q * S2)
                add(R1, k, ts, lr, F1, p1 * SP)
            add(PPS, S, ts, lp, SP, SG)
            for k in ((tour, "All"), (tour, surf)):
                p = pop.setdefault(k, [0.0, 0.0, 0.0, 0.0])
                p[0] += F1
                p[1] += SP
                p[2] += DF
                p[3] += S2
    return {"P1": P1, "Q": Q, "RQ": RQ, "R1": R1, "PPS": PPS, "pop": pop, "names": names,
            "sides": n_sides, "excluded": n_excl}


def _package(rep: dict, now: float) -> dict:
    lam = {"P1": _lam(H1), "Q": _lam(H2), "RQ": _lam(HR), "R1": _lam(HR), "PPS": _lam(HP)}
    players: dict = {}
    for tag in ("P1", "Q", "RQ", "R1"):
        for (pid, surf), v in rep[tag].items():
            players.setdefault(str(pid), {}).setdefault(tag, {})[surf] = [
                round(x, 4) for x in _dec(v[:2], v[2], now, lam[tag])]
    for pid, v in rep["PPS"].items():
        players.setdefault(str(pid), {})["PPS"] = [round(x, 3) for x in _dec(v[:2], v[2], now, lam["PPS"])]
    for pid, d in players.items():
        try:
            nm = rep["names"].get(int(pid))
        except (TypeError, ValueError):
            nm = None
        if nm:
            d["name"] = nm
    return {"model": MODEL, "built_at": now, "players": players,
            "pop": {f"{k[0]}|{k[1]}": v for k, v in rep["pop"].items()},
            "sides": rep["sides"], "excluded": rep["excluded"]}


def build() -> dict:
    from . import database as db
    from .ace_ratings import _db_rows
    if not getattr(db, "_READY", False) or db.TennisMatch is None:
        return {"ok": False, "error": "database not ready"}
    t0 = time.time()
    out = _package(replay(_db_rows()), time.time())
    try:
        db.cache_set(CACHE_KEY, out, ttl_seconds=None)
    except Exception as exc:  # noqa: BLE001
        logger.warning("df ratings persist failed: %s", str(exc)[:160])
    with _lock:
        _state["ratings"] = out
    s = {"ok": True, "sides": out["sides"], "excluded": out["excluded"],
         "players": len(out["players"]), "seconds": round(time.time() - t0, 1)}
    logger.info("DF_RATINGS | built | %s", s)
    return s


def _ratings():
    r = _state.get("ratings")
    if r is not None:
        return r
    with _lock:
        if _state.get("ratings") is None:
            try:
                from . import database as db
                got = db.cache_get(CACHE_KEY)
            except Exception:  # noqa: BLE001
                got = None
            if isinstance(got, dict) and got.get("players"):
                _state["ratings"] = got
        return _state.get("ratings")


def lookup(server_id, returner_id, surface: str, tour: str) -> dict | None:
    r = _ratings()
    if not r or not r.get("players"):
        return None
    tour = "WTA" if str(tour or "").upper() == "WTA" else "ATP"
    surf = surface if surface in _SURF else "Hard"
    now, built = time.time(), float(r.get("built_at") or time.time())
    popd = {tuple(k.split("|")): v for k, v in (r.get("pop") or {}).items()}
    m1a, m1s, mqa, mqs = _mus(popd, tour, surf)
    P = r["players"]
    sp, rp = P.get(str(server_id)) or {}, P.get(str(returner_id)) or {}

    def g(d, tag, key, h):
        return _dec((d.get(tag) or {}).get(key) or [0.0, 0.0], built, now, _lam(h))
    p1 = min(0.95, max(0.30, _shrink(g(sp, "P1", "All", H1), g(sp, "P1", surf, H1), K1, m1a, m1s)))
    q = min(0.5, max(0.005, _shrink(g(sp, "Q", "All", H2), g(sp, "Q", surf, H2), K2, mqa, mqs)))
    rq = _rf(g(rp, "RQ", "All", HR), g(rp, "RQ", surf, HR))
    r1 = _rf(g(rp, "R1", "All", HR), g(rp, "R1", surf, HR))
    pp = _dec(sp.get("PPS") or [0.0, 0.0], built, now, _lam(HP))
    pps = (pp[0] + KP * 6.3) / (pp[1] + KP)
    return {"p1": p1, "q": q, "rq": rq, "r1": r1, "pps": pps,
            "n_srv_points": round(g(sp, "P1", "All", H1)[1], 1),
            "n_second_serves": round(g(sp, "Q", "All", H2)[1], 1),
            "server_name": sp.get("name"), "returner_name": rp.get("name"), "built_at": built}


def nb_p_over(mu: float, line: float, alpha: float = NB_ALPHA) -> float:
    """P(count > line) under a negative binomial with mean mu (NB2, var = mu + a mu^2)."""
    mu = max(1e-6, float(mu))
    k_max = int(math.floor(float(line)))
    if k_max < 0:
        return 1.0
    r = 1.0 / alpha
    p = r / (r + mu)
    pk = p ** r
    cdf = pk
    for k in range(k_max):
        pk = pk * (k + r) / (k + 1) * (1 - p)
        cdf += pk
    return max(0.0, min(1.0, 1.0 - cdf))


def project(req, tg_projection, cpr, court, indoor, line) -> tuple:
    """(detail, reason): the shadow projection for one Double Faults request."""
    lk = lookup(req.player_id, req.opponent_id, req.surface, req.tour)
    if not lk:
        return None, "df ratings not built"
    if not isinstance(tg_projection, (int, float)) or tg_projection <= 0:
        return None, "no Total Games length"
    from .constants import GENERIC_SURFACE_CPR as _GSC
    pace_d = (float(cpr) - float(_GSC.get(req.surface, 36))) if isinstance(cpr, (int, float)) else 0.0
    try:
        from . import venues as _ven
        elev = _ven.elevation_for(req.court or court or "")
    except Exception:  # noqa: BLE001
        elev = None
    sp_exp = (float(tg_projection) / 2.0) * lk["pps"]
    p1, q = lk["p1"], lk["q"]
    p1r = min(0.97, p1 * lk["r1"])
    terms = {"const": COEF["const"],
             "returner_pressure": COEF["log_rq"] * math.log(max(0.2, lk["rq"])),
             "returner_first_serve": COEF["first_shift"] * (math.log(1 - p1r) - math.log(1 - p1)),
             "pace": COEF["pace"] * pace_d / 10.0,
             "altitude": COEF["elev_km"] * max(0.0, float(elev or 0.0)) / 1000.0,
             "indoor": COEF["indoor"] if indoor else 0.0,
             "surface": COEF["clay"] if req.surface == "Clay" else COEF["grass"] if req.surface == "Grass" else 0.0,
             "tour": COEF["wta"] if str(req.tour or "").upper() == "WTA" else 0.0}
    mean = sp_exp * (1 - p1) * q * math.exp(sum(terms.values()))
    out = {"model": MODEL, "mean": round(mean, 2),
           "p_over": (round(nb_p_over(mean, line), 4) if isinstance(line, (int, float)) else None),
           "first_serve_pct": round(100 * p1, 1), "second_serve_miss_pct": round(100 * q, 1),
           "expected_service_points": round(sp_exp, 1), "expected_second_serves": round(sp_exp * (1 - p1), 1),
           "returner_pressure": round(lk["rq"], 3), "returner_first_serve": round(lk["r1"], 3),
           "factors": {k: round(math.exp(v), 4) for k, v in terms.items()}, "elevation_m": elev,
           "nb_alpha": NB_ALPHA}
    return out, None


# ── THE FORWARD TEST, PRE-REGISTERED 2026-10-19 BEFORE ANY RESULT (FREEZE_LOG 32) ──
# Sample   every Double Faults priced play (both books; the bot and the website
#          pricer), graded by src/priced_plays from completed matches
#          (retirements void), whose match started 2026-10-19 .. 2026-11-02 ET,
#          with both the posted number and the shadow number recorded.
# Old      NB(mean = the posted projection, alpha 0.217 — the chain's fitted
#          pre-match dispersion); new NB(mean = the shadow mean, alpha 0.162).
# Scores   (1) mean log-likelihood of the actual count, (2) Brier score of
#          P(over the posted line); calibration by deciles reported for both.
# Check    of the plays whose line moved between the first and the last pricing,
#          the share where each model's FIRST number sat on the side the line
#          moved to — reported, never a target, never decides.
# Decision live only if the shadow beats the posted chain on BOTH (1) and (2)
#          over at least 100 graded plays; under 100 by 11/02, the window extends
#          once by a week. Reported per posted model_version (never pooled).
FT_START, FT_END, FT_MIN_N = "2026-10-19", "2026-11-02", 100


def _nb_logpmf(k: int, mu: float, alpha: float) -> float:
    r = 1.0 / alpha
    mu = max(1e-9, float(mu))
    return (math.lgamma(k + r) - math.lgamma(r) - math.lgamma(k + 1)
            + r * math.log(r / (r + mu)) + k * math.log(mu / (r + mu)))


def forward_test(start: str = FT_START, end: str = FT_END) -> dict:
    from . import database as db
    from .priced_plays import PREFIX
    try:
        from zoneinfo import ZoneInfo
        et = ZoneInfo("America/New_York")
    except Exception:  # noqa: BLE001
        et = timezone(timedelta(hours=-4))
    lo = datetime.fromisoformat(start).replace(tzinfo=et).timestamp()
    hi = (datetime.fromisoformat(end) + timedelta(days=1)).replace(tzinfo=et).timestamp()
    by_ver: dict = {}
    for r in db.cache_values_with_prefix(PREFIX, limit=60000):
        if r.get("prop_type") != "Double Faults" or r.get("status") != "graded":
            continue
        st = r.get("start_ts") or r.get("priced_at") or 0
        if not (lo <= float(st) < hi):
            continue
        if not all(isinstance(r.get(k), (int, float)) for k in ("actual", "final", "shadow_mean", "line")):
            continue
        by_ver.setdefault(r.get("model_version") or "?", []).append(r)
    out = {"window": [start, end], "min_n": FT_MIN_N, "by_model_version": {}}
    for ver, rs in by_ver.items():
        n = len(rs)
        ll_o = ll_n = br_o = br_n = 0.0
        cal = {"old": [], "new": []}
        moved = ant_o = ant_n = 0
        for r in rs:
            k = int(round(r["actual"]))
            line = float(r["line"])
            hit = 1.0 if r["actual"] > line else 0.0
            po_o = nb_p_over(r["final"], line, NB_ALPHA_CHAIN)
            po_n = (r["shadow_p_over"] if isinstance(r.get("shadow_p_over"), (int, float))
                    else nb_p_over(r["shadow_mean"], line, NB_ALPHA))
            ll_o += _nb_logpmf(k, r["final"], NB_ALPHA_CHAIN)
            ll_n += _nb_logpmf(k, r["shadow_mean"], NB_ALPHA)
            br_o += (po_o - hit) ** 2
            br_n += (po_n - hit) ** 2
            cal["old"].append((po_o, hit))
            cal["new"].append((po_n, hit))
            fl, ff, fs = r.get("first_line"), r.get("first_final"), r.get("first_shadow_mean")
            if all(isinstance(x, (int, float)) for x in (fl, ff, fs)) and abs(line - fl) > 1e-9:
                moved += 1
                up = line > fl
                ant_o += int((ff > fl) == up)
                ant_n += int((fs > fl) == up)

        def _deciles(pairs):
            pairs = sorted(pairs)
            if len(pairs) < 10:
                return []
            m = len(pairs) // 10
            return [{"pred": round(sum(p for p, _ in pairs[i * m:(i + 1) * m]) / m, 3),
                     "obs": round(sum(h for _, h in pairs[i * m:(i + 1) * m]) / m, 3)} for i in range(10)]
        res = {"n": n, "loglik": {"old": round(ll_o / n, 4), "new": round(ll_n / n, 4)} if n else None,
               "brier": {"old": round(br_o / n, 4), "new": round(br_n / n, 4)} if n else None,
               "calibration": {"old": _deciles(cal["old"]), "new": _deciles(cal["new"])},
               "line_moves": {"n": moved, "old_anticipated": round(ant_o / moved, 3) if moved else None,
                              "new_anticipated": round(ant_n / moved, 3) if moved else None}}
        if n >= FT_MIN_N:
            res["verdict"] = ("NEW WINS — eligible to go live" if (ll_n > ll_o and br_n < br_o)
                              else "NEW DOES NOT WIN — stays in shadow")
        else:
            res["verdict"] = f"insufficient sample ({n} < {FT_MIN_N})"
        out["by_model_version"][ver] = res
    return out


def status() -> dict:
    r = _ratings()
    return {"model": MODEL, "available": bool(r and r.get("players")),
            "built_at": (datetime.fromtimestamp(r["built_at"], timezone.utc).isoformat(timespec="seconds")
                         if r and r.get("built_at") else None),
            "players": len((r or {}).get("players") or {}), "sides": (r or {}).get("sides"),
            "excluded": (r or {}).get("excluded"), "last_build": _state["last_build"],
            "last_error": _state["last_error"], "daily": _state["daily"]}


def start_daily() -> None:
    """Built at startup when missing or older than 36h, then daily at 06:25 ET
    (after the 06:15 ace ratings). Never fetches."""
    if (os.getenv("DF_RATINGS_DAILY", "1") or "1").strip().lower() not in ("1", "true", "yes", "on"):
        return

    def _next():
        try:
            from zoneinfo import ZoneInfo
            et = ZoneInfo("America/New_York")
        except Exception:  # noqa: BLE001
            et = timezone(timedelta(hours=-4))
        now = datetime.now(et)
        nxt = now.replace(hour=6, minute=25, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        return nxt.astimezone(timezone.utc)

    def _loop():
        try:
            r = _ratings()
            if not r or (time.time() - float(r.get("built_at") or 0)) > 36 * 3600:
                time.sleep(150)          # after the ace ratings' startup build
                _state["last_build"] = build()
        except Exception as exc:  # noqa: BLE001
            logger.exception("DF_RATINGS startup build failed")
            _state["last_error"] = str(exc)[:200]
        while True:
            nxt = _next()
            _state["daily"]["next_at"] = nxt.isoformat(timespec="seconds")
            time.sleep(max(60.0, (nxt - datetime.now(timezone.utc)).total_seconds()))
            try:
                _state["last_build"] = build()
                _state["last_error"] = None
            except Exception as exc:  # noqa: BLE001
                logger.exception("DF_RATINGS daily build failed")
                _state["last_error"] = str(exc)[:200]

    threading.Thread(target=_loop, name="df-ratings-daily", daemon=True).start()
