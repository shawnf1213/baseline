"""Calibrated-rank backtest (operator 2026-11-03: "lets do a calibrated backtest").

OFFLINE ONLY: reads rows.json / calibration.json written by fetch_rows.py. No network.

Question: rank the NBA board by the calibrated chance (= by p_side within a model
version) instead of by the framework confidence?

Pools: identical for every arm -- the stored `qualified` rows (graded or void) of ONE
(model_version, book, slate). Never pooled across model_version.

Arms
  A  live: sort (-framework confidence, -edge_sd). edge_sd is not a row field, so the
     tie-break uses p_side (edge_sd = |fair - line| / sd is ~|PHI^-1(p_side)| on a normal,
     i.e. monotone in p_side). Random tie-breaking is run as a sensitivity.
  B  calibrated: sort (-p_side, -|edge|).
  C  (optional) B order + p_side >= t, t chosen on the PREVIOUS version only.
  C2 (optional) A order + p_side >= t, same t.
Each arm then applies board.py's one-prop-per-player, pick_star (single-stat props,
no coin flip), bot.py's list (NBA_MAX_PLAYS=10 with the star first), slip_legs (star,
then strongest plays one per game, 4 legs) and pair_slips ([1,2], [3,4]).

Calibration is scored with an OUT-OF-SAMPLE slope: for each (version, slate) k is the
MAP fit (same prior and solver as src/nba_priced.slope_fits) on that version's OTHER
slates' graded priced lines. The stored in-sample k is reported beside it.
"""
import csv
import json
import math
import os
import random
import collections as C

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
os.makedirs(OUT, exist_ok=True)

D = json.load(open(os.path.join(HERE, "rows.json"), encoding="utf-8"))
ROWS = D["rows"]
CAL = json.load(open(os.path.join(HERE, "calibration.json"), encoding="utf-8"))
SLOPES = CAL.get("slopes") or {}

# Oldest first (nba/versions.py CHANGES order).
VERSIONS = ["2026.10.16-early-season", "2026.10.21-points-by-shot", "2026.10.22-fair-edge",
            "2026.10.27-opponent-absences", "2026.10.28-absence-fit", "2026.10.31-matchup"]
SKIPPED = ["2026.10.22-uncapped", "2026.10.27-role-prior", "2026.11.03-calibrated"]
EARLY_REF = ("2026.10.16-early-season", "2026.10.21-points-by-shot")  # before confidence_fair_edge
STAR_ELIGIBLE = ("pts", "reb", "ast", "fg3m")
COMBO = ("pra", "pr", "pa", "ra")
KNIFE = {"fg3m": 0.5, "pts": 2.0, "reb": 1.0, "ast": 1.0, "nba_fantasy_pts": 3.0,
         "pra": 3.0, "pr": 2.5, "pa": 2.5, "ra": 1.5}
NBA_MAX_PLAYS, SLIP_LEGS, MAX_SLIPS = 10, 4, 2
K0, SD0 = 0.36, 0.15
NBOOT = 5000
RNG = random.Random(20261104)


def dump(name, obj):
    with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, default=str)


# ── helpers ─────────────────────────────────────────────────────────────────
def sig(z):
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def logit(p):
    p = min(max(float(p), 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def whole(r):
    return float(r["line"]) == int(r["line"])


def p_push(r):
    """0 on a half line; 1 - p_over - p_side on a whole-line UNDER; None (unknown) on a
    whole-line OVER (p_under is not a row field)."""
    if not whole(r):
        return 0.0
    if r["lean"] == "UNDER":
        return max(0.0, 1.0 - r["p_over"] - r["p_side"])
    return None


def cal_p(r, k):
    """nba/calibration.calibrated_p: sigmoid(k * logit(p_side / (1 - p_push)))."""
    pp = p_push(r) or 0.0
    p = r["p_side"] / (1.0 - pp) if pp < 0.999 else r["p_side"]
    return sig(k * logit(p))


def coin_flip(r):
    ref = r.get("projection_mean") if r["model_version"] in EARLY_REF else r.get("projection")
    if not isinstance(ref, (int, float)):
        ref = r.get("projection")
    ke = KNIFE.get(r["prop"])
    return bool(ke and isinstance(ref, (int, float)) and abs(float(ref) - float(r["line"])) < ke)


def star_eligible(r):
    # prior_season_only rows never qualify (REQUIRE_CURRENT_SEASON drops them before
    # _passes); preseason rows are never recorded (pricedlines.record).
    return r["prop"] in STAR_ELIGIBLE and not coin_flip(r)


def game_of(r):
    return (frozenset((r.get("team"), r.get("opponent"))) if r.get("team") and r.get("opponent")
            else ("player", r.get("player")))


def proj_err(r):
    if r["status"] != "graded" or not isinstance(r.get("actual"), (int, float)):
        return None
    pm = r.get("projection_mean") if isinstance(r.get("projection_mean"), (int, float)) else r.get("projection")
    if not isinstance(pm, (int, float)):
        return None
    return float(r["actual"]) - float(pm)


KEY_A = lambda r: (-(r["confidence"] or 0), -r["p_side"])            # noqa: E731
KEY_B = lambda r: (-r["p_side"], -abs(r.get("edge") or 0.0))          # noqa: E731


def key_b_push(r):  # sensitivity: rank by the calibrated chance itself (p_push in)
    pp = p_push(r) or 0.0
    return (-(r["p_side"] / (1 - pp)), -abs(r.get("edge") or 0.0))


def rank(pool, key):
    seen, out = set(), []
    for r in sorted(pool, key=key):
        if r["player"] in seen:
            continue
        seen.add(r["player"])
        out.append(r)
    return out


def pick_star(R):
    for r in R:
        if star_eligible(r):
            return r
    return None


def top_list(R, star):
    top = R[:NBA_MAX_PLAYS]
    if star is not None:
        top = [star] + [r for r in top if r is not star][:max(0, NBA_MAX_PLAYS - 1)]
    return top


def slip_legs(R, star, n=SLIP_LEGS):
    out = [star] if star is not None else []
    seen = {game_of(star)} if star is not None else set()
    for r in R:
        if len(out) >= n:
            break
        if r is star:
            continue
        g = game_of(r)
        if g in seen:
            continue
        seen.add(g)
        out.append(r)
    return out


def pair_slips(legs):
    return [legs[i:i + 2] for i in range(0, len(legs) // 2 * 2, 2)][:MAX_SLIPS]


def res_of(r):
    return r["result"] if r["status"] == "graded" else "VOID"


def slip_fallback(legs):
    """The brief's rule when the settle order can't be reproduced: cashed only when both
    legs are W; void when any leg is PUSH/VOID and none is L; otherwise lost."""
    rs = [res_of(r) for r in legs]
    if all(x == "W" for x in rs):
        return "W"
    if "L" in rs:
        return "L"
    return "VOID"


def slip_live(legs):
    """backend/slipview.result() as it runs on NBA rows (they carry no resolved_at):
    VOID and no L -> REFUNDED; VOID beside L -> L; L -> L; else W if any W else PUSH."""
    rs = [res_of(r) for r in legs]
    if "VOID" in rs:
        return "REFUNDED" if "L" not in rs else "L"
    if "L" in rs:
        return "L"
    return "W" if "W" in rs else "PUSH"


def slip_tipoff_order(legs):
    """Sensitivity: slipview.result() with resolved_at proxied by tip-off (first
    deciding leg = earlier tip-off): a void that tips before the miss refunds."""
    rs = [res_of(r) for r in legs]
    if "VOID" in rs and "L" in rs:
        v = min(r["tipoff"] for r, x in zip(legs, rs) if x == "VOID")
        m = min(r["tipoff"] for r, x in zip(legs, rs) if x == "L")
        return "REFUNDED" if v < m else "L"
    return slip_live(legs)


# ── 1. slope fits: stored check + leave-one-slate-out ───────────────────────
def fit_k(zy, prior=True):
    k = K0
    for _ in range(60):
        g = h = 0.0
        for z, y in zy:
            q = 1.0 / (1.0 + math.exp(-k * z))
            g += (y - q) * z
            h -= q * (1 - q) * z * z
        if prior:
            g -= (k - K0) / SD0 ** 2
            h -= 1.0 / SD0 ** 2
        if h == 0:
            break
        step = g / h
        k -= step
        if abs(step) < 1e-9:
            break
    return k


def slope_rows(v, exclude_slate=None):
    out = []
    for r in ROWS:
        if r["model_version"] != v or r["status"] != "graded" or r.get("result") not in ("W", "L"):
            continue
        if exclude_slate and r["slate_date"] == exclude_slate:
            continue
        ps = r.get("p_side")
        if not isinstance(ps, (int, float)) or not 0.5 <= ps < 1.0:
            continue
        out.append((logit(ps), 1 if r["result"] == "W" else 0))
    return out


KFIT = {}
for v in VERSIONS:
    allrows = slope_rows(v)
    slates = sorted({r["slate_date"] for r in ROWS if r["model_version"] == v})
    KFIT[v] = {"stored_k": (SLOPES.get(v) or {}).get("k"), "stored_n": (SLOPES.get(v) or {}).get("n"),
               "refit_k_all": round(fit_k(allrows), 4), "refit_n_all": len(allrows), "loso": {}}
    for s in slates:
        zy = slope_rows(v, exclude_slate=s)
        KFIT[v]["loso"][s] = {"k": round(fit_k(zy), 4), "n_fit": len(zy)} if zy else {"k": K0, "n_fit": 0}
dump("k_fits.json", KFIT)
print("k fits:", {v: (KFIT[v]["stored_k"], KFIT[v]["refit_k_all"],
                      {s: x["k"] for s, x in KFIT[v]["loso"].items()}) for v in VERSIONS})


def k_loso(r):
    return KFIT[r["model_version"]]["loso"][r["slate_date"]]["k"]


def k_stored(r):
    return KFIT[r["model_version"]]["stored_k"]


# ── 2. pools ────────────────────────────────────────────────────────────────
book_slate_rows = C.Counter((r["book"], r["slate_date"]) for r in ROWS)
book_slate_ver = C.Counter((r["book"], r["slate_date"], r["model_version"]) for r in ROWS)
POOLS = C.OrderedDict()
for v in VERSIONS:
    keys = sorted({(r["book"], r["slate_date"]) for r in ROWS if r["model_version"] == v})
    for b, s in keys:
        P = [r for r in ROWS if r["model_version"] == v and r["book"] == b and r["slate_date"] == s
             and r.get("qualified") and r["status"] in ("graded", "void")]
        if P:
            POOLS[(v, b, s)] = P
with open(os.path.join(OUT, "pools.csv"), "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["version", "book", "slate", "qualified_pool", "graded", "void", "version_rows_on_book_slate",
                "all_rows_on_book_slate", "version_share", "partial_pool"])
    for (v, b, s), P in POOLS.items():
        share = book_slate_ver[(b, s, v)] / book_slate_rows[(b, s)]
        w.writerow([v, b, s, len(P), sum(1 for r in P if r["status"] == "graded"),
                    sum(1 for r in P if r["status"] == "void"), book_slate_ver[(b, s, v)],
                    book_slate_rows[(b, s)], round(share, 3), share < 0.5])
PARTIAL = {k for k in POOLS if book_slate_ver[(k[1], k[2], k[0])] / book_slate_rows[(k[1], k[2])] < 0.5}
print("pools:", len(POOLS), "partial (version < 50% of the book-slate's rows):", sorted(PARTIAL))


# ── 3. arm C threshold, chosen on the previous version only ─────────────────
GRID = [round(0.52 + 0.02 * i, 2) for i in range(15)]   # 0.52 .. 0.80


def select(pool, key, thr=None):
    P = [r for r in pool if thr is None or r["p_side"] >= thr]
    R = rank(P, key)
    star = pick_star(R)
    lst = top_list(R, star)
    legs = slip_legs(R, star)
    return {"R": R, "star": star, "list": lst, "legs": legs, "slips": pair_slips(legs)}


def wl(plays):
    w = sum(1 for r in plays if r["status"] == "graded" and r["result"] == "W")
    l_ = sum(1 for r in plays if r["status"] == "graded" and r["result"] == "L")
    return w, l_


THRESH = {}
for i, v in enumerate(VERSIONS):
    if i == 0:
        THRESH[v] = {"t": None, "chosen_on": None, "why": "no earlier version"}
        continue
    prev = VERSIONS[i - 1]
    best = None
    table = {}
    for t in GRID:
        W = L_ = 0
        for k, P in POOLS.items():
            if k[0] != prev:
                continue
            sel = select(P, KEY_B, t)
            a, b = wl(sel["list"])
            W += a
            L_ += b
        table[t] = {"W": W, "L": L_, "hit": round(W / (W + L_), 4) if W + L_ else None}
        if W + L_ >= 30 and (best is None or W / (W + L_) > best[1]):
            best = (t, W / (W + L_))
    THRESH[v] = {"t": best[0] if best else None, "chosen_on": prev,
                 "rule": "max top-10 list hit rate under arm B with p_side >= t, >= 30 W/L, on the previous version",
                 "grid_on_previous": table}
dump("arm_c_thresholds.json", THRESH)
print("arm C thresholds:", {v: (THRESH[v]["t"], THRESH[v]["chosen_on"]) for v in VERSIONS})

# ── 4. selections per pool per arm ──────────────────────────────────────────
ARMS = {"A": (KEY_A, None), "B": (KEY_B, None)}
SEL = {}
for k, P in POOLS.items():
    v = k[0]
    SEL[(k, "A")] = select(P, KEY_A)
    SEL[(k, "B")] = select(P, KEY_B)
    SEL[(k, "B_push")] = select(P, key_b_push)
    t = THRESH[v]["t"]
    if t is not None:
        SEL[(k, "C")] = select(P, KEY_B, t)
        SEL[(k, "C2")] = select(P, KEY_A, t)

with open(os.path.join(OUT, "selections.csv"), "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["version", "book", "slate", "arm", "selection", "rank", "player", "team", "opponent", "prop",
                "line", "lean", "p_side", "framework_conf", "edge", "cal_p_loso", "cal_p_stored", "coin_flip",
                "status", "result", "actual", "projection_mean", "error"])
    for (k, arm), s in SEL.items():
        v, b, sl = k
        for name in ("star", "legs", "list"):
            plays = [s["star"]] if name == "star" else s[name]
            for i, r in enumerate(plays):
                if r is None:
                    continue
                e = proj_err(r)
                w.writerow([v, b, sl, arm, name, i + 1, r["player"], r["team"], r["opponent"], r["prop"],
                            r["line"], r["lean"], r["p_side"], r["confidence"], r["edge"],
                            round(cal_p(r, k_loso(r)), 4), round(cal_p(r, k_stored(r)), 4), coin_flip(r),
                            r["status"], res_of(r), r.get("actual"), r.get("projection_mean"),
                            round(e, 3) if e is not None else None])

SLIPROWS = []
for (k, arm), s in SEL.items():
    for j, legs in enumerate(s["slips"]):
        SLIPROWS.append({"version": k[0], "book": k[1], "slate": k[2], "arm": arm, "slip": j + 1,
                         "legs": " + ".join(f"{r['player']} {r['prop']} {r['lean']} {r['line']}" for r in legs),
                         "leg_results": "/".join(res_of(r) for r in legs),
                         "fallback": slip_fallback(legs), "live_slipview": slip_live(legs),
                         "tipoff_order": slip_tipoff_order(legs)})
with open(os.path.join(OUT, "slips.csv"), "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(SLIPROWS[0].keys()))
    w.writeheader()
    w.writerows(SLIPROWS)

# ── 5. metrics ──────────────────────────────────────────────────────────────
# Per-prop MAE on every graded line of the version: a fixed scale so the selected
# plays' error can be read free of prop mix (same normaliser for every arm).
PROP_MAE = {}
for v in VERSIONS:
    acc = C.defaultdict(list)
    for r in ROWS:
        if r["model_version"] == v:
            e = proj_err(r)
            if e is not None:
                acc[r["prop"]].append(abs(e))
    PROP_MAE[v] = {p: sum(x) / len(x) for p, x in acc.items()}

BANDS = [(50, 55), (55, 60), (60, 65), (65, 70), (70, 101)]


def metrics(plays):
    plays = [r for r in plays if r is not None]
    W = sum(1 for r in plays if r["status"] == "graded" and r["result"] == "W")
    L_ = sum(1 for r in plays if r["status"] == "graded" and r["result"] == "L")
    P_ = sum(1 for r in plays if r["status"] == "graded" and r["result"] == "PUSH")
    V_ = sum(1 for r in plays if r["status"] == "void")
    errs = [(proj_err(r), r) for r in plays]
    errs = [(e, r) for e, r in errs if e is not None]
    out = {"n": len(plays), "W": W, "L": L_, "PUSH": P_, "VOID": V_,
           "hit": round(W / (W + L_), 4) if W + L_ else None,
           "n_err": len(errs),
           "bias": round(sum(e for e, _ in errs) / len(errs), 3) if errs else None,
           "mae": round(sum(abs(e) for e, _ in errs) / len(errs), 3) if errs else None,
           "nmae": (round(sum(abs(e) / PROP_MAE[r["model_version"]][r["prop"]] for e, r in errs) / len(errs), 3)
                    if errs else None),
           "combo_share": round(sum(1 for r in plays if r["prop"] in COMBO) / len(plays), 3) if plays else None,
           "over_share": round(sum(1 for r in plays if r["lean"] == "OVER") / len(plays), 3) if plays else None,
           "mean_p_side": round(sum(r["p_side"] for r in plays) / len(plays), 4) if plays else None,
           "mean_conf": round(sum(r["confidence"] for r in plays) / len(plays), 2) if plays else None}
    for tag, kf in (("loso", k_loso), ("stored", k_stored)):
        ys = [(cal_p(r, kf(r)), 1 if r["result"] == "W" else 0) for r in plays
              if r["status"] == "graded" and r["result"] in ("W", "L")]
        if not ys:
            out[tag] = None
            continue
        brier = sum((c - y) ** 2 for c, y in ys) / len(ys)
        ll = sum(-(y * math.log(c) + (1 - y) * math.log(1 - c)) for c, y in ys) / len(ys)
        bands = {}
        for lo, hi in BANDS:
            sub = [(c, y) for c, y in ys if lo <= c * 100 < hi]
            if sub:
                bands[f"{lo}-{hi - 1 if hi < 101 else 100}"] = {
                    "n": len(sub), "pred": round(100 * sum(c for c, _ in sub) / len(sub), 1),
                    "hit": round(100 * sum(y for _, y in sub) / len(sub), 1)}
        mc = sum(c for c, _ in ys) / len(ys)
        out[tag] = {"brier": round(brier, 4), "logloss": round(ll, 4), "mean_cal": round(mc, 4),
                    "gap_pts": round(100 * (mc - sum(y for _, y in ys) / len(ys)), 1), "bands": bands}
    return out


def slip_metrics(slips, grader):
    rs = [grader(s) for s in slips]
    cnt = C.Counter(rs)
    w, l_ = cnt.get("W", 0), cnt.get("L", 0)
    return {"slips": len(rs), "cashed": w, "lost": l_,
            "void_or_refund": cnt.get("VOID", 0) + cnt.get("REFUNDED", 0), "push": cnt.get("PUSH", 0),
            "cash_rate": round(w / (w + l_), 4) if w + l_ else None}


def collect(v, arm, book="all", exclude=frozenset()):
    star, legs, lst, slips, pools, no_star = [], [], [], [], 0, 0
    for k in POOLS:
        if k[0] != v or (book != "all" and k[1] != book) or k in exclude or (k, arm) not in SEL:
            continue
        s = SEL[(k, arm)]
        pools += 1
        if s["star"] is None:
            no_star += 1
        else:
            star.append(s["star"])
        legs += s["legs"]
        lst += s["list"]
        slips += s["slips"]
    return {"pools": pools, "pools_without_star": no_star, "star": metrics(star), "legs": metrics(legs),
            "list": metrics(lst), "slips_fallback": slip_metrics(slips, slip_fallback),
            "slips_live_slipview": slip_metrics(slips, slip_live),
            "slips_tipoff_order": slip_metrics(slips, slip_tipoff_order)}


MET = {}
for v in VERSIONS:
    MET[v] = {}
    for arm in ("A", "B", "B_push", "C", "C2"):
        MET[v][arm] = {bk: collect(v, arm, bk) for bk in ("all", "prizepicks", "underdog")}
        MET[v][arm]["all_excl_partial"] = collect(v, arm, "all", exclude=PARTIAL)
dump("metrics_by_version.json", MET)

# overlap between A and B
OVL = {}
for v in VERSIONS:
    same_star = tot_star = 0
    shared_list = n_list = shared_legs = n_legs = 0
    for k in POOLS:
        if k[0] != v:
            continue
        a, b = SEL[(k, "A")], SEL[(k, "B")]
        if a["star"] is not None or b["star"] is not None:
            tot_star += 1
            same_star += int(a["star"] is b["star"])
        shared_list += len({id(r) for r in a["list"]} & {id(r) for r in b["list"]})
        n_list += len(a["list"])
        shared_legs += len({id(r) for r in a["legs"]} & {id(r) for r in b["legs"]})
        n_legs += len(a["legs"])
    OVL[v] = {"same_star": f"{same_star}/{tot_star}", "list_shared": f"{shared_list}/{n_list}",
              "legs_shared": f"{shared_legs}/{n_legs}"}
dump("overlap.json", OVL)


# ── 6. paired bootstrap B - A by slate (and by game, supplementary) ─────────
def cluster_sums(v, arm_x, arm_y, sel_name, by):
    """{cluster: [Wx, Nx, Wy, Ny]} over the selected plays."""
    acc = C.defaultdict(lambda: [0, 0, 0, 0])
    for k in POOLS:
        if k[0] != v or (k, arm_x) not in SEL or (k, arm_y) not in SEL:
            continue
        for j, arm in ((0, arm_x), (2, arm_y)):
            s = SEL[(k, arm)]
            plays = ([s["star"]] if s["star"] is not None else []) if sel_name == "star" else s[sel_name]
            for r in plays:
                if r["status"] != "graded" or r["result"] not in ("W", "L"):
                    continue
                c = k[2] if by == "slate" else (k[2], game_of(r))
                acc[c][j] += 1 if r["result"] == "W" else 0
                acc[c][j + 1] += 1
    if by == "game":   # make sure clusters with plays in only one arm exist in both
        pass
    return acc


def boot(v, sel_name, by, arm_x="A", arm_y="B"):
    acc = cluster_sums(v, arm_x, arm_y, sel_name, by)
    cl = list(acc.values())
    if not cl:
        return None
    tot = [sum(x[i] for x in cl) for i in range(4)]
    if not tot[1] or not tot[3]:
        return None
    obs = tot[2] / tot[3] - tot[0] / tot[1]
    diffs = []
    for _ in range(NBOOT):
        smp = [cl[RNG.randrange(len(cl))] for _ in cl]
        s = [sum(x[i] for x in smp) for i in range(4)]
        if s[1] and s[3]:
            diffs.append(s[2] / s[3] - s[0] / s[1])
    diffs.sort()
    lo, hi = diffs[int(0.025 * len(diffs))], diffs[int(0.975 * len(diffs)) - 1]
    return {"clusters": len(cl), "diff_pts": round(100 * obs, 1), "ci95_pts": [round(100 * lo, 1), round(100 * hi, 1)],
            "p_B_better": round(sum(1 for d in diffs if d > 0) / len(diffs), 3),
            "nA_WL": tot[1], "nB_WL": tot[3], "thin": len(cl) < 5}


BOOT = {}
for v in VERSIONS:
    BOOT[v] = {}
    for sel_name in ("list", "legs"):
        BOOT[v][sel_name] = {"by_slate": boot(v, sel_name, "slate"), "by_game": boot(v, sel_name, "game")}
dump("bootstrap.json", BOOT)


# ── 7. supplementary: within-pool concordance of each ranking number ────────
def concord(v):
    """Over every (W, L) pair of qualified rows in the same pool: share where the W row
    has the higher number (ties 0.5). Framework confidence alone, p_side alone."""
    by_slate = C.defaultdict(lambda: [0.0, 0.0, 0])
    for k, P in POOLS.items():
        if k[0] != v:
            continue
        Ws = [r for r in P if r["status"] == "graded" and r["result"] == "W"]
        Ls = [r for r in P if r["status"] == "graded" and r["result"] == "L"]
        for a in Ws:
            for b in Ls:
                ca = 1.0 if a["confidence"] > b["confidence"] else 0.5 if a["confidence"] == b["confidence"] else 0.0
                cb = 1.0 if a["p_side"] > b["p_side"] else 0.5 if a["p_side"] == b["p_side"] else 0.0
                x = by_slate[k[2]]
                x[0] += ca
                x[1] += cb
                x[2] += 1
    cl = list(by_slate.values())
    if not cl:
        return None
    tot = [sum(x[i] for x in cl) for i in range(3)]
    diffs = []
    for _ in range(2000):
        smp = [cl[RNG.randrange(len(cl))] for _ in cl]
        s = [sum(x[i] for x in smp) for i in range(3)]
        diffs.append((s[1] - s[0]) / s[2])
    diffs.sort()
    return {"pairs": tot[2], "auc_framework": round(tot[0] / tot[2], 4), "auc_p_side": round(tot[1] / tot[2], 4),
            "diff_ci95_by_slate": [round(diffs[50], 4), round(diffs[1949], 4)], "slates": len(cl)}


CONC = {v: concord(v) for v in VERSIONS}
dump("concordance.json", CONC)


# ── 8. sensitivity: arm A with random tie-breaks inside equal framework confidence ──
def rand_a(v, draws=400):
    acc = {"star": [], "legs": [], "list": []}
    rng = random.Random(7)
    pools = [P for k, P in POOLS.items() if k[0] == v]
    for _ in range(draws):
        tot = {"star": [0, 0], "legs": [0, 0], "list": [0, 0]}
        for P in pools:
            noise = {id(r): rng.random() for r in P}
            s = select(P, lambda r: (-(r["confidence"] or 0), noise[id(r)]))
            for name in tot:
                plays = ([s["star"]] if s["star"] is not None else []) if name == "star" else s[name]
                a, b = wl(plays)
                tot[name][0] += a
                tot[name][1] += a + b
        for name in tot:
            if tot[name][1]:
                acc[name].append(tot[name][0] / tot[name][1])
    return {name: {"mean_hit": round(sum(x) / len(x), 4), "p05": round(sorted(x)[int(0.05 * len(x))], 4),
                   "p95": round(sorted(x)[int(0.95 * len(x)) - 1], 4)} for name, x in acc.items() if x}


SENS = {"A_random_ties": {v: rand_a(v) for v in VERSIONS}}
dump("sensitivity.json", SENS)

# top-k hit curve of the deduped ranking (no star logic), per arm
TOPK = {}
for v in VERSIONS:
    TOPK[v] = {}
    for arm in ("A", "B"):
        cur = []
        for kk in range(1, 21):
            W = L_ = 0
            for k in POOLS:
                if k[0] != v:
                    continue
                a, b = wl(SEL[(k, arm)]["R"][:kk])
                W += a
                L_ += b
            cur.append({"k": kk, "W": W, "L": L_, "hit": round(W / (W + L_), 4) if W + L_ else None})
        TOPK[v][arm] = cur
dump("topk_curves.json", TOPK)

# skipped versions, for the record
SK = {}
for v in SKIPPED:
    rv = [r for r in ROWS if r["model_version"] == v]
    SK[v] = {"rows": len(rv), "status": dict(C.Counter(r["status"] for r in rv)),
             "qualified": sum(1 for r in rv if r.get("qualified")),
             "slates": sorted({r["slate_date"] for r in rv}),
             "has_confidence_framework": any("confidence_framework" in r for r in rv)}
dump("skipped_versions.json", SK)
print("done; outputs in", OUT)
