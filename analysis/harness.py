"""The monthly measurement harness — what the graded record says, by prop,
book, surface, rank band and month, with a walk-forward gate simulation.

WHY THIS EXISTS (2026-10-14). Every model decision since June — shadowing
Aces, the prop base-rate table, the DF cap, the bias clamp — was argued from a
one-off probe that lived in a chat window and was lost at the next compaction.
The record itself has everything those probes needed: the line, the
projection, the confidence, the actual stat and the result for every posted
play. This reads it once and answers the standing questions in one report, so
the next ruling is made from the same numbers as the last one.

WHAT IT MEASURES
  record        W-L by book, prop, month, surface, rank band, list, the ⭐
  breakeven     against the two-leg bar (57.74%) with a Wilson interval, so a
                prop at 60% on n=20 is not mistaken for one at 60% on n=200
  calibration   does the published confidence order outcomes (AUC, bands); for
                the mixture props, whose confidence is a win probability (see
                memory: standardised-edge-beats-confidence), the band-by-band
                gap between the number shown and the rate realised
  z             standardised edge |projection − line| / σ for the
                projection-lean props, σ parsed from the breakdown's
                consistency label as the 2026-09-24 analysis did
  error         |actual − projection| by prop and month — the only test of the
                model that does not depend on the line, which on a pick'em
                board never moves
  walk-forward  for each month, the per-prop gate the record would have
                supported BEFORE that month (the bot's own convention: pushes
                count as wins, ≥20 graded), and what applying it would have
                done — the 2026-09-29 analysis, re-run every month
  NFL / NBA     the same record and error tables on the team sports

PUSHES. The published record counts a push as a win (recap convention). Every
table shows that rate and the strict W/(W+L) beside it; the strict one is the
honest comparison against a breakeven.

NO MODEL LOGIC. This reads and reports. It changes nothing and recommends
nothing; rulings stay with the operator.

RUN
  railway run -p ac937057-cffe-4d0e-bee1-1546cdb054d1 \
              -s fc24dfe5-5a75-455c-aad6-bf02b08a0860 -e production -- \
      python analysis/harness.py [--cache <json>] [--out analysis/reports] [--months N]

  The record endpoints are member-gated; `railway run` injects the service
  token. `--cache` saves the raw pull so a report can be re-cut offline with
  `python analysis/harness.py --cache <json>`. The raw pull holds per-pick rows
  and stays OUT of the repo (write it to the scratchpad); the report holds
  aggregates only and is committed under analysis/reports/.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import sys
from zoneinfo import ZoneInfo

import pandas as pd

BASE = os.getenv("BASELINE_API_URL", "https://backend-production-84ab.up.railway.app").rstrip("/")
ET = ZoneInfo("America/New_York")
BREAKEVEN = 0.5774          # two-leg power play at 3x: 1/sqrt(3)
MIN_GATE_N = 20             # a prop needs this many graded picks before a rate means anything
CONF_BANDS = [(0, 60), (60, 65), (65, 70), (70, 75), (75, 80), (80, 101)]
RANK_BANDS = [(1, 30, "1-30"), (31, 100, "31-100"), (101, 250, "101-250"), (251, 10**6, "251+")]
NFL_LOG_START = "2026-09-21"   # before this the table holds a scanned dump, not posted plays
# Props whose side comes from a scenario-mixture P(over): their confidence is a
# probability. The rest take their side from sign(projection − line).
MIXTURE_PROPS = {"Break Points Won", "Fantasy Score", "Player Total Games Won", "Break Points Saved"}
LEAN_PROPS = {"Aces", "Total Games", "Double Faults"}
SIGMA_RE = re.compile(r"(?:σ|\\u03c3)\s*=\s*([0-9]+(?:\.[0-9]+)?)")

sys.stdout.reconfigure(encoding="utf-8")


# ── FETCH ────────────────────────────────────────────────────────────────────
def _get(path: str, params: dict = None) -> dict:
    import requests
    tok = (os.getenv("BASELINE_SERVICE_TOKEN") or "").strip()
    if not tok:
        sys.exit("BASELINE_SERVICE_TOKEN is not set — run under `railway run` or pass --cache")
    r = requests.get(f"{BASE}{path}", params=params or None,
                     headers={"X-Service-Token": tok}, timeout=300)
    r.raise_for_status()
    return r.json()


def fetch_all() -> dict:
    return {
        "pulled_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "tennis": _get("/api/results/record", {"full": 1}),
        "nfl": _get("/api/nfl/results/record"),
        "nba": _get("/api/nba/results/record"),
    }


# ── SHAPE ────────────────────────────────────────────────────────────────────
def slate_date(generated_at: str) -> str | None:
    """The bot's rule: a list built from noon ET onward is tomorrow's card."""
    try:
        g = dt.datetime.fromisoformat(str(generated_at).replace("Z", "+00:00")).astimezone(ET)
    except Exception:  # noqa: BLE001
        return None
    d = g.date() + dt.timedelta(days=1) if g.hour >= 12 else g.date()
    return d.isoformat()


def rank_band(r) -> str:
    try:
        r = int(r)
    except (TypeError, ValueError):
        return "unknown"
    for lo, hi, label in RANK_BANDS:
        if lo <= r <= hi:
            return label
    return "unknown"


def _num(v):
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _loads(v):
    if isinstance(v, dict):
        return v
    try:
        return json.loads(v) if v else {}
    except Exception:  # noqa: BLE001
        return {}


def _sigma(breakdown) -> float | None:
    """σ from the consistency component label ("High variance (σ=2.8) …")."""
    cb = _loads(breakdown)
    label = str((cb.get("consistency") or {}).get("label") or "")
    m = SIGMA_RE.search(label)
    return float(m.group(1)) if m else None


def tennis_frame(payload: dict) -> pd.DataFrame:
    rows = []
    for book, picks in (("prizepicks", payload.get("picks") or []),
                        ("underdog", (payload.get("underdog") or {}).get("picks") or [])):
        for p in picks:
            if p.get("excluded_from_record"):
                continue
            d = slate_date(p.get("generated_at"))
            if not d:
                continue
            line = _num(p.get("line"))
            if line is None:
                line = _num(p.get("original_line"))
            proj = _num(p.get("model_projection"))
            sigma = _sigma(p.get("confidence_breakdown"))
            z = (abs(proj - line) / sigma) if (sigma and proj is not None and line is not None) else None
            rows.append({
                "sport": "tennis", "book": book, "date": d, "month": d[:7],
                "player": p.get("player"), "prop": p.get("prop_type"),
                "line": line, "projection": proj,
                "lean": (p.get("lean") or "").upper(),
                "confidence": _num(p.get("confidence")),
                "result": str(p.get("result") or "PENDING").upper().strip(),
                "actual": _num(p.get("result_value")),
                "surface": p.get("surface") or "unknown",
                "rank_band": rank_band(p.get("player_rank")),
                "has_rank": p.get("player_rank") is not None,
                "star": bool(p.get("is_potd")),
                "group": p.get("pick_group") or "",
                "z_stored": _num(p.get("edge_sigma")),
                "sigma": sigma, "z": z,
            })
    return pd.DataFrame(rows)


def team_frame(payload: dict, sport: str) -> pd.DataFrame:
    rows = []
    for p in payload.get("picks") or []:
        if p.get("excluded_from_record"):
            continue
        d = str(p.get("slate_date") or "")
        if not d or (sport == "nfl" and d < NFL_LOG_START):
            continue
        conf = _num(p.get("confidence"))
        if sport == "nfl" and conf is not None and conf <= 1:
            conf = round(conf * 100, 1)
        rows.append({
            "sport": sport, "book": p.get("book") or "prizepicks", "date": d, "month": d[:7],
            "player": p.get("player"), "prop": p.get("prop_type"),
            "line": _num(p.get("line")), "projection": _num(p.get("model_projection")),
            "lean": (p.get("lean") or "").upper(), "confidence": conf,
            "result": str(p.get("result") or "PENDING").upper().strip(),
            "actual": _num(p.get("result_value")),
            "surface": "", "rank_band": "", "has_rank": False, "group": "",
            "star": bool(p.get("is_potd") or p.get("is_star")),
            "z_stored": None, "sigma": None, "z": None,
        })
    return pd.DataFrame(rows)


# ── METRICS ──────────────────────────────────────────────────────────────────
def wilson(k: int, n: int, zc: float = 1.96) -> tuple:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    den = 1 + zc * zc / n
    centre = (p + zc * zc / (2 * n)) / den
    half = zc * math.sqrt(p * (1 - p) / n + zc * zc / (4 * n * n)) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


def tally(df: pd.DataFrame) -> dict:
    w = int((df.result == "W").sum())
    l = int((df.result == "L").sum())
    pu = int((df.result == "PUSH").sum())
    graded = w + l + pu
    out = {"n": graded, "W": w, "L": l, "PUSH": pu,
           "rate": ((w + pu) / graded) if graded else None,
           "strict": (w / (w + l)) if (w + l) else None}
    lo, hi = wilson(w, w + l)
    out["lo"], out["hi"] = lo, hi
    return out


def pct(x) -> str:
    return "—" if x is None else f"{100 * x:.1f}%"


def auc(df: pd.DataFrame, col: str) -> float | None:
    """Mann–Whitney AUC of `col` for W vs L — 0.5 means it does not order outcomes."""
    d = df[df.result.isin(["W", "L"]) & df[col].notna()]
    pos, neg = d[d.result == "W"], d[d.result == "L"]
    if len(pos) < 10 or len(neg) < 10:
        return None
    ranks = d[col].rank(method="average")
    u = ranks[d.result == "W"].sum() - len(pos) * (len(pos) + 1) / 2
    return float(u / (len(pos) * len(neg)))


def md_table(headers: list, rows: list) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return "\n".join(out)


def verdict(t: dict) -> str:
    if t["strict"] is None or t["W"] + t["L"] < MIN_GATE_N:
        return ""
    return "above" if t["lo"] > BREAKEVEN else ("below" if t["hi"] < BREAKEVEN else "unclear")


def record_row(label, t: dict) -> list:
    return [label, f"{t['W']}-{t['L']}" + (f"-{t['PUSH']}" if t["PUSH"] else ""),
            pct(t["rate"]), pct(t["strict"]), f"{pct(t['lo'])}–{pct(t['hi'])}", t["n"], verdict(t)]


REC_HEAD = ["", "W-L(-P)", "record %", "strict %", "95% CI (strict)", "n", "vs breakeven"]
CHRONO_KEYS = {"month", "date"}


def by(df: pd.DataFrame, key, order=None, min_n: int = 1) -> str:
    rows = []
    groups = df.groupby(key, dropna=False)
    if order:
        keys = order
    elif key in CHRONO_KEYS:
        keys = sorted(groups.groups.keys())
    else:
        keys = sorted(groups.groups.keys(), key=lambda k: -len(groups.get_group(k)))
    for k in keys:
        if k not in groups.groups:
            continue
        g = groups.get_group(k)
        t = tally(g)
        if t["n"] >= min_n:
            rows.append(record_row(k, t))
    return md_table(REC_HEAD, rows) if rows else "_nothing graded_"


def error_table(df: pd.DataFrame, key) -> str:
    d = df[df.result.isin(["W", "L", "PUSH"]) & df.actual.notna() & df.projection.notna()].copy()
    if d.empty:
        return "_no graded picks with an actual value_"
    d["err"] = d.actual - d.projection
    d["abs"] = d.err.abs()
    groups = d.groupby(key)
    keys = sorted(groups.groups.keys()) if key in CHRONO_KEYS else \
        sorted(groups.groups.keys(), key=lambda k: -len(groups.get_group(k)))
    rows = []
    for k in keys:
        g = groups.get_group(k)
        mean_line = g.line.abs().mean()
        rows.append([k, len(g), f"{g.err.mean():+.2f}", f"{g['abs'].mean():.2f}",
                     f"{g['abs'].median():.2f}",
                     pct(g["abs"].mean() / mean_line) if mean_line else "—"])
    return md_table(["", "n", "bias (actual−proj)", "MAE", "median |err|", "MAE ÷ mean line"], rows)


def confidence_table(df: pd.DataFrame, calibrated: bool = False) -> str:
    """Hit rate by confidence band. With `calibrated`, the gap between the number
    shown (as a probability) and the rate realised — meaningful only for the
    mixture props, whose confidence IS P(side)."""
    d = df[df.result.isin(["W", "L"]) & df.confidence.notna()]
    if len(d) < 30:
        return "_fewer than 30 decided picks_"
    rows = []
    for lo, hi in CONF_BANDS:
        g = d[(d.confidence >= lo) & (d.confidence < hi)]
        if len(g):
            t = tally(g)
            row = [f"{lo}–{hi - 1}" if hi < 101 else f"{lo}+", f"{t['W']}-{t['L']}", pct(t["strict"]), t["W"] + t["L"]]
            if calibrated:
                shown = g.confidence.mean() / 100
                row.insert(1, f"{100 * shown:.1f}")
                row.append(f"{100 * (t['strict'] - shown):+.1f}pp" if t["strict"] is not None else "—")
            rows.append(row)
    a = auc(d, "confidence")
    head = f"AUC of confidence for W vs L: **{a:.3f}**" if a is not None else "AUC: not enough decided picks"
    head += " (0.500 = no ordering)"
    if calibrated:
        shown = d.confidence.mean() / 100
        real = (d.result == "W").mean()
        head += f". Shown **{100 * shown:.1f}** vs realised **{100 * real:.1f}%** ({100 * (real - shown):+.1f}pp, n={len(d)})"
        hdr = ["confidence", "shown", "W-L", "strict %", "n", "realised − shown"]
    else:
        hdr = ["confidence", "W-L", "strict %", "n"]
    return head + "\n\n" + md_table(hdr, rows)


def z_table(df: pd.DataFrame, col: str, label: str) -> str:
    d = df[df.result.isin(["W", "L"]) & df[col].notna()].copy()
    if len(d) < 50:
        return f"_fewer than 50 decided picks carry {label}_"
    d["q"] = pd.qcut(d[col].rank(method="first"), 5, labels=["Q1 (smallest z)", "Q2", "Q3", "Q4", "Q5 (largest z)"])
    rows = []
    for q, g in d.groupby("q", observed=True):
        t = tally(g)
        rows.append([q, f"{g[col].min():.2f}–{g[col].max():.2f}", f"{t['W']}-{t['L']}", pct(t["strict"]), t["W"] + t["L"]])
    a = auc(d, col)
    return f"AUC of {label} for W vs L: **{a:.3f}** (n={len(d)})\n\n" + md_table(["quintile", "z range", "W-L", "strict %", "n"], rows)


def walk_forward(df: pd.DataFrame) -> str:
    """Per month: the gate the record supported BEFORE the month, and its effect.
    Rates use the bot's convention (pushes count as wins), as PROP_BASE_RATE does."""
    d = df[df.result.isin(["W", "L", "PUSH"])].copy()
    if d.empty:
        return "_nothing graded_"
    rows = []
    for m in sorted(d.month.unique()):
        prior = d[d.date < f"{m}-01"]
        cur = d[d.month == m]
        rates = {}
        for prop, g in prior.groupby("prop"):
            t = tally(g)
            if t["n"] >= MIN_GATE_N and t["rate"] is not None:
                rates[prop] = t["rate"]
        allowed = {p for p, r in rates.items() if r >= BREAKEVEN}
        unknown = {p for p in cur.prop.unique() if p not in rates}
        kept = cur[cur.prop.isin(allowed | unknown)]
        ta, tk = tally(cur), tally(kept)
        rows.append([m, f"{ta['W']}-{ta['L']}", pct(ta["rate"]),
                     f"{tk['W']}-{tk['L']}", pct(tk["rate"]),
                     f"{len(kept)}/{len(cur)}",
                     ", ".join(sorted(p for p in rates if p not in allowed)) or "—"])
    return md_table(["month", "all W-L", "all record %", "gated W-L", "gated record %", "kept", "gate would have dropped"], rows)


# ── REPORT ───────────────────────────────────────────────────────────────────
def section(title: str, body: str) -> str:
    return f"\n## {title}\n\n{body}\n"


def glance(frames: list) -> str:
    rows = []
    for label, df in frames:
        if df is None or df.empty:
            rows.append([label, "—", "—", "—", "—", "no graded picks"])
            continue
        t = tally(df)
        months = sorted(df.month.unique())[-3:]
        trend = " → ".join(pct(tally(df[df.month == m])["strict"]) for m in months)
        rows.append([label, f"{t['W']}-{t['L']}" + (f"-{t['PUSH']}" if t["PUSH"] else ""),
                     pct(t["strict"]), f"{pct(t['lo'])}–{pct(t['hi'])}", trend, verdict(t)])
    return md_table(["", "W-L(-P)", "strict %", "95% CI", "last 3 months (strict)", "vs breakeven"], rows)


def tennis_report(df: pd.DataFrame, months: int | None) -> str:
    out = []
    if df.empty:
        return section("Tennis", "_no picks_")
    graded = df[df.result.isin(["W", "L", "PUSH"])]
    first, last = df.date.min(), df.date.max()
    out.append(section("Tennis — the record",
                       f"{len(df)} picks logged {first} → {last}, {len(graded)} graded, "
                       f"{int((df.result == 'PENDING').sum())} pending. Two-leg breakeven {100 * BREAKEVEN:.2f}%. "
                       f"A player rank is stored on {int(df.has_rank.sum())} picks, so the rank-band tables cover "
                       f"only those.\n\n" + by(df, "book", order=["prizepicks", "underdog"])))
    for book in ("prizepicks", "underdog"):
        b = df[df.book == book]
        if b.empty:
            continue
        mo = sorted(b.month.unique())
        if months:
            mo = mo[-months:]
        bm = b[b.month.isin(mo)]
        out.append(section(f"{book} — by prop", by(b, "prop")))
        out.append(section(f"{book} — by month", by(bm, "month")))
        out.append(section(f"{book} — ⭐ Pick of the Day by month", by(bm[bm.star], "month")))
        out.append(section(f"{book} — by surface", by(b, "surface")))
        out.append(section(f"{book} — by player rank band (picks with a stored rank)",
                           by(b[b.has_rank], "rank_band", order=[x[2] for x in RANK_BANDS])))
        out.append(section(f"{book} — by list", by(b, "group")))
        out.append(section(f"{book} — projection error by prop (graded picks with an actual)",
                           error_table(b, "prop")))
        out.append(section(f"{book} — projection error by month", error_table(bm, "month")))
        out.append(section(f"{book} — does the published confidence order outcomes (all props)",
                           confidence_table(b)))
        out.append(section(f"{book} — mixture props: the confidence shown vs the rate realised",
                           confidence_table(b[b.prop.isin(MIXTURE_PROPS)], calibrated=True)))
        out.append(section(f"{book} — projection-lean props: standardised edge |proj − line| / σ",
                           z_table(b[b.prop.isin(LEAN_PROPS)], "z", "z (σ from the breakdown label)")))
        out.append(section(f"{book} — walk-forward prop gate (record % ≥ {100 * BREAKEVEN:.2f}% on ≥{MIN_GATE_N} prior graded, the bot's convention)",
                           walk_forward(b)))
    return "".join(out)


def team_report(df: pd.DataFrame, sport: str, months: int | None) -> str:
    name = sport.upper()
    if df.empty:
        return section(name, "_no graded picks yet_")
    graded = df[df.result.isin(["W", "L", "PUSH"])]
    out = [section(f"{name} — the record",
                   f"{len(df)} picks logged {df.date.min()} → {df.date.max()}, {len(graded)} graded.\n\n"
                   + by(df, "book", order=["prizepicks", "underdog"]))]
    out.append(section(f"{name} — by prop", by(df, "prop")))
    df2 = df.copy()
    df2["book+prop"] = df2.book + " · " + df2.prop.astype(str)
    out.append(section(f"{name} — by book and prop", by(df2, "book+prop")))
    days = sorted(df.date.unique())
    if months:
        days = days[-(months * 8):]
    out.append(section(f"{name} — by slate", by(df[df.date.isin(days)], "date")))
    out.append(section(f"{name} — ⭐ by slate", by(df[df.star], "date")))
    out.append(section(f"{name} — projection error by prop", error_table(df, "prop")))
    out.append(section(f"{name} — does the published confidence order outcomes", confidence_table(df)))
    return "".join(out)


def build_report(data: dict, months: int | None) -> tuple[str, dict]:
    t = tennis_frame(data.get("tennis") or {})
    nfl = team_frame(data.get("nfl") or {}, "nfl")
    nba = team_frame(data.get("nba") or {}, "nba")
    when = data.get("pulled_at", "")[:16].replace("T", " ")
    frames = [("tennis · PrizePicks", t[t.book == "prizepicks"] if not t.empty else t),
              ("tennis · Underdog", t[t.book == "underdog"] if not t.empty else t),
              ("NFL", nfl), ("NBA", nba)]
    head = (f"# Baseline measurement harness — {dt.date.today().isoformat()}\n\n"
            f"Record pulled {when} UTC. Pushes count as wins in `record %`; `strict %` is W/(W+L) and is what the "
            f"breakeven column judges (a prop is *above* only when the whole 95% interval clears {100 * BREAKEVEN:.2f}%, "
            f"*below* only when the whole interval misses it).\n")
    body = head + section("At a glance", glance(frames)) \
        + tennis_report(t, months) + team_report(nfl, "nfl", months) + team_report(nba, "nba", months)
    summary = {}
    for label, df in frames:
        if df is None or df.empty:
            continue
        tt = tally(df)
        summary[label] = {"W": tt["W"], "L": tt["L"], "PUSH": tt["PUSH"], "strict": tt["strict"],
                          "by_prop": {p: {"W": x["W"], "L": x["L"], "PUSH": x["PUSH"], "strict": x["strict"]}
                                      for p, g in df.groupby("prop") for x in [tally(g)]}}
    return body, summary


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cache", help="read the raw pull from this JSON if it exists, else write it there")
    ap.add_argument("--out", default="analysis/reports", help="report directory")
    ap.add_argument("--months", type=int, default=None, help="limit the month tables to the last N months")
    a = ap.parse_args()

    data = None
    if a.cache and os.path.exists(a.cache):
        with open(a.cache, encoding="utf-8") as f:
            data = json.load(f)
        print(f"read cached pull from {a.cache} ({data.get('pulled_at', '?')})")
    if data is None:
        data = fetch_all()
        if a.cache:
            os.makedirs(os.path.dirname(a.cache) or ".", exist_ok=True)
            with open(a.cache, "w", encoding="utf-8") as f:
                json.dump(data, f)
            print(f"raw pull cached to {a.cache}")

    report, summary = build_report(data, a.months)
    os.makedirs(a.out, exist_ok=True)
    stamp = dt.date.today().isoformat()
    path = os.path.join(a.out, f"harness_{stamp}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(report)
    with open(os.path.join(a.out, f"harness_{stamp}.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1)
    print(report)
    print(f"\nreport written to {path}")


if __name__ == "__main__":
    main()
