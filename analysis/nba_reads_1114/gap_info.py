"""What does the market know that the NBA model does not? (operator 2026-11-15:
"figure out the information we lack compared to books ... injuries cant be the
only gap between us and the market").

OFFLINE on the read-only dumps (priced lines with their first and last pricing,
posted picks with closing lines, stored starters per date, game logs through
11/14). Live projection model only: 2026.10.31-matchup and 2026.11.03-calibrated
lines (same projections), read separately where it matters.

  A  POSTED PICKS vs THE CLOSE: how far the line moved after we posted, and
     which way (toward our lean = the market later agreed).
  B  EVERY PRICED LINE, FIRST vs LAST PRICING: does the market's move carry
     information our projection never caught up with?
  C  LATE / UNLISTED ABSENCES: regulars (own team, opponent) who did not play
     but were not out on our report at the last pricing.
  D  ROLE CHANGES ON THE NIGHT: started tonight but usually comes off the bench,
     and the reverse (stored starters per date).
  E  WHAT EXPLAINS THE BOOK'S DISAGREEMENT, and what of it predicts the result.
"""
import collections as C
import json
import math
import os
import sys
import unicodedata as ud
from datetime import datetime, timezone

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
S = r"D:\claude-tmp\claude\9cd73c0fba3c2402\e8d667b1-a1a0-4c03-a151-233c281e0f94\scratchpad\status1114"
RAW = json.load(open(os.path.join(S, "nbapp_raw.json"), encoding="utf-8"))["rows"]
PICKS = json.load(open(os.path.join(S, "nba_picks.json"), encoding="utf-8"))
STARTERS = json.load(open(os.path.join(S, "starters_2027.json"), encoding="utf-8"))
LOGS = pd.read_parquet(os.path.join(S, "logs", "player_game_logs_2027.parquet"))
LIVE = ("2026.10.31-matchup", "2026.11.03-calibrated")
ALIAS = {"GS": "GSW", "SA": "SAS", "NY": "NYK", "NO": "NOP", "UTAH": "UTA", "WSH": "WAS", "PHO": "PHX", "BRK": "BKN"}


def norm(s):
    s = "".join(c for c in ud.normalize("NFKD", str(s or "")) if not ud.combining(c))
    s = s.lower().replace(".", "").replace("-", " ").replace("'", "")
    toks = [t for t in s.split() if t not in ("jr", "sr", "ii", "iii", "iv")]
    return " ".join(toks)


def tm(t):
    t = str(t or "").upper()
    return ALIAS.get(t, t)


def mean(x):
    return float(np.mean(x)) if len(x) else float("nan")


def hit(rows):
    w = sum(1 for r in rows if r.get("result") == "W")
    l = sum(1 for r in rows if r.get("result") == "L")
    return (100.0 * w / (w + l) if w + l else float("nan")), w + l


LOGS["game_date"] = pd.to_datetime(LOGS["game_date"])
LOGS["key"] = LOGS["player_name"].map(norm)
LOGS["team"] = LOGS["team_abbreviation"].map(tm)
LOGS["min"] = LOGS["min"].astype(float)
LOGS["d"] = LOGS["game_date"].dt.strftime("%Y-%m-%d")
played = {(r.d, r.team): set() for r in LOGS.itertuples()}
for r in LOGS.itertuples():
    if r.min > 0:
        played[(r.d, r.team)].add(r.key)
team_games = LOGS.groupby("team")["d"].apply(lambda s: sorted(set(s))).to_dict()
pid_of = dict(zip(LOGS["key"], LOGS["player_id"].astype(str)))
name_of_pid = dict(zip(LOGS["player_id"].astype(str), LOGS["key"]))


def regulars(team, day):
    """Players with 20+ minutes a game over 3+ of the team's games before `day`."""
    g = LOGS[(LOGS["team"] == team) & (LOGS["d"] < day) & (LOGS["min"] > 0)]
    agg = g.groupby("key")["min"].agg(["mean", "size"])
    return {k: float(v["mean"]) for k, v in agg.iterrows() if v["mean"] >= 20 and v["size"] >= 3}


_reg_memo = {}


def regs(team, day):
    k = (team, day)
    if k not in _reg_memo:
        _reg_memo[k] = regulars(team, day)
    return _reg_memo[k]


def ts(x):
    try:
        t = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()
    except Exception:  # noqa: BLE001
        return None


out = []


def say(s=""):
    print(s)
    out.append(s)


# ── A. posted picks vs the close ─────────────────────────────────────────────
say("# A. Posted picks vs the closing line (11/03 on, W/L, record rows)")
pp = [p for p in PICKS if p.get("model_version") in LIVE and not p.get("excluded_from_record") and not p.get("preseason")
      and p.get("result") in ("W", "L") and isinstance(p.get("closing_line"), (int, float))
      and isinstance(p.get("line"), (int, float))]
tow, agn, same = [], [], []
for p in pp:
    mv = p["closing_line"] - p["line"]
    signed = mv if p["lean"] == "OVER" else -mv          # + = the market moved toward our side
    p["_clv"] = signed
    (tow if signed > 0 else agn if signed < 0 else same).append(p)
say(f"- {len(pp)} posted picks with a closing line: moved TOWARD our lean {len(tow)}, AGAINST {len(agn)}, unchanged {len(same)}")
for lab, g in (("toward", tow), ("against", agn), ("unchanged", same)):
    h, n = hit(g)
    say(f"  - {lab:9s}: hit {h:.1f}% (n {n}), mean move {mean([abs(p['_clv']) for p in g]) if g else 0:.2f}")
gen = [(ts(p["closing_line_at"]) - ts(p["generated_at"])) / 3600 for p in pp if ts(p.get("closing_line_at")) and ts(p.get("generated_at"))]
say(f"- hours from posting to the closing read: median {np.median(gen):.1f}, 10-90% {np.quantile(gen, .1):.1f}-{np.quantile(gen, .9):.1f}")

# ── B. every priced line: first vs last pricing ─────────────────────────────
say("\n# B. Every priced line: the market's move between our first and last pricing")
L = [r for r in RAW if r.get("model_version") in LIVE and r.get("status") == "graded"
     and all(isinstance(r.get(k), (int, float)) for k in ("actual", "line", "first_line", "projection", "first_projection",
                                                          "projection_mean"))]
for r in L:
    r["_dline"] = r["line"] - r["first_line"]
    r["_dproj"] = r["projection"] - r["first_projection"]
    tip, last, first = ts(r.get("tipoff")), r.get("priced_at"), r.get("first_priced_at")
    r["_lead_last"] = (tip - last) / 60 if tip and last else None      # minutes before tip
    r["_lead_first"] = (tip - first) / 3600 if tip and first else None  # hours before tip
moved = [r for r in L if abs(r["_dline"]) > 0]
say(f"- {len(L)} graded live lines; the line moved between first and last pricing on {len(moved)} ({100 * len(moved) / len(L):.1f}%)")
say(f"- our last pricing: median {np.median([r['_lead_last'] for r in L if r['_lead_last'] is not None]):.0f} min before tip; "
    f"first pricing median {np.median([r['_lead_first'] for r in L if r['_lead_first'] is not None]):.1f} h before tip")
# the FIRST lean (what an 11:00 post would have taken) by the later move
fl = [r for r in L if r.get("first_lean") in ("OVER", "UNDER")]
for r in fl:
    s = r["_dline"] if r["first_lean"] == "OVER" else -r["_dline"]
    r["_toward"] = 1 if s > 0 else -1 if s < 0 else 0
    fl_res = None
    if r["actual"] != r["first_line"]:
        fl_res = 1 if ((r["actual"] > r["first_line"]) == (r["first_lean"] == "OVER")) else 0
    r["_first_hit"] = fl_res
for lab, sgn in (("toward", 1), ("against", -1), ("unmoved", 0)):
    g = [r for r in fl if r["_toward"] == sgn and r["_first_hit"] is not None]
    say(f"  - first lean, line later moved {lab:8s}: hit at the first line {100 * mean([r['_first_hit'] for r in g]):.1f}% (n {len(g)})")
# did we follow the market's move? and does the move predict the result beyond our LAST projection?
mv = [r for r in moved if r["_dproj"] is not None]
same_dir = sum(1 for r in mv if np.sign(r["_dproj"]) == np.sign(r["_dline"]) and r["_dproj"] != 0)
say(f"- on moved lines our projection moved the same way {same_dir} / {len(mv)}; mean |line move| {mean([abs(r['_dline']) for r in mv]):.2f}, "
    f"mean our move in the line's direction {mean([r['_dproj'] * np.sign(r['_dline']) for r in mv]):+.2f}")
X = np.array([[1.0, r["_dline"] / max(1.0, r["first_line"]), r["_dproj"] / max(1.0, r["first_line"])] for r in L])
Y = np.array([(r["actual"] - r["projection_mean"]) / max(1.0, r["line"]) for r in L])
b, *_ = np.linalg.lstsq(X, Y, rcond=None)
res = Y - X @ b
se = np.sqrt(np.diag(np.linalg.inv(X.T @ X) * (res @ res) / (len(Y) - 3)))
say(f"- residual (actual − our LAST projection) on the line's move and ours (shares of the line): line move {b[1]:+.3f} "
    f"(SE {se[1]:.3f}), our move {b[2]:+.3f} (SE {se[2]:.3f}) — a positive line-move slope = the market learned something we never priced")

# ── C. late / unlisted absences ──────────────────────────────────────────────
say("\n# C. Regulars who did not play but were NOT out on our report at the last pricing")


def flagged_out(r):
    names = set()
    for m in (r.get("absence_fit") or {}).get("mates") or []:
        s = str(m)
        if s.endswith(":out"):
            names.add(norm(s.rsplit(":", 1)[0]))
    return names


for r in L:
    team, day = tm(r.get("team")), r["slate_date"]
    opp = tm(r.get("opponent"))
    me = norm(r["player"])
    pl_t = played.get((day, team))
    pl_o = played.get((day, opp))
    r["_surprise_own"], r["_surprise_opp"], r["_known_own"] = [], [], []
    if pl_t is None:
        continue
    fo = flagged_out(r)
    for k, m in regs(team, day).items():
        if k == me or k in pl_t:
            continue
        (r["_known_own"] if k in fo else r["_surprise_own"]).append((k, m))
    if pl_o is not None:
        oo = {norm(x) for x in (r.get("opp_absent_out") or [])}
        for k, m in regs(opp, day).items():
            if k not in pl_o and k not in oo:
                r["_surprise_opp"].append((k, m))
own = [r for r in L if r["_surprise_own"]]
none_ = [r for r in L if not r["_surprise_own"] and r.get("team")]
say(f"- lines with a teammate regular out but NOT on our report: {len(own)} of {len(L)} ({100 * len(own) / len(L):.1f}%); "
    f"players involved: {len({(r['slate_date'], k) for r in own for k, _ in r['_surprise_own']})}")
for lab, g in (("unlisted teammate out", own), ("no unlisted absence", none_)):
    say(f"  - {lab:22s}: residual {mean([r['actual'] - r['projection_mean'] for r in g]):+.2f}, line − ours "
        f"{mean([r['line'] - r['projection_mean'] for r in g]):+.2f}, minutes residual "
        f"{mean([r['minutes_actual'] - r['minutes'] for r in g if isinstance(r.get('minutes_actual'), (int, float)) and isinstance(r.get('minutes'), (int, float))]):+.2f}, "
        f"OVER-lean hit {hit([x for x in g if x.get('lean') == 'OVER'])[0]:.1f}%, UNDER-lean hit {hit([x for x in g if x.get('lean') == 'UNDER'])[0]:.1f}%")
oppg = [r for r in L if r["_surprise_opp"]]
say(f"- lines where an OPPONENT regular sat and our opponent term did not count him: {len(oppg)} ({100 * len(oppg) / len(L):.1f}%): "
    f"residual {mean([r['actual'] - r['projection_mean'] for r in oppg]):+.2f}, line − ours {mean([r['line'] - r['projection_mean'] for r in oppg]):+.2f}")
# were the unlisted ones on ESPN's report at all? (we only know our flags) — list the most frequent names
cnt = C.Counter(k for r in own for k, _ in r["_surprise_own"])
say("  - most frequent unlisted absentees (line count): " + ", ".join(f"{k} ({n})" for k, n in cnt.most_common(12)))

# ── D. role change on the night ──────────────────────────────────────────────
say("\n# D. Started tonight vs his usual role (stored starters per date)")
start_days = sorted(STARTERS)


def start_rate(pid, day):
    prior = [d for d in start_days if d < day]
    games = [d for d in prior if (d, None) is not None and any(True for _ in [0])]
    s = n = 0
    for d in prior:
        team_today = STARTERS[d].get(pid)
        if team_today is not None:
            s += 1
    # games he played before `day`
    k = name_of_pid.get(pid)
    gp = LOGS[(LOGS["player_id"].astype(str) == pid) & (LOGS["d"] < day) & (LOGS["min"] > 0)]
    n = len(gp)
    return (s / n if n else None), n


for r in L:
    pid = pid_of.get(norm(r["player"]))
    r["_role"] = None
    if not pid or r["slate_date"] not in STARTERS:
        continue
    started = pid in STARTERS[r["slate_date"]]
    rate, n = start_rate(pid, r["slate_date"])
    if rate is None or n < 3:
        continue
    r["_role"] = ("promoted" if started and rate < 0.3 else "demoted" if (not started and rate > 0.7)
                  else "usual starter" if started else "usual bench")
for lab in ("promoted", "demoted", "usual starter", "usual bench"):
    g = [r for r in L if r["_role"] == lab]
    if not g:
        continue
    mr = [r["minutes_actual"] - r["minutes"] for r in g if isinstance(r.get("minutes_actual"), (int, float))
          and isinstance(r.get("minutes"), (int, float))]
    say(f"- {lab:13s}: n {len(g):5d}  minutes residual {mean(mr):+.2f}  stat residual {mean([r['actual'] - r['projection_mean'] for r in g]):+.2f}  "
        f"line − ours {mean([r['line'] - r['projection_mean'] for r in g]):+.2f}  OVER hit {hit([x for x in g if x.get('lean') == 'OVER'])[0]:.1f}%  "
        f"UNDER hit {hit([x for x in g if x.get('lean') == 'UNDER'])[0]:.1f}%")

# ── E. what explains the book's disagreement, and what predicts the result ──
say("\n# E. The book's disagreement (line − ours) and the result, by input (shares of the line; one row per player/prop/slate)")
best = {}
for r in L:
    k = (r["slate_date"], r["player"], r["prop"])
    if k not in best or r.get("book") == "prizepicks":
        best[k] = r
U = [r for r in best.values() if r.get("_role") is not None]


def feats(r):
    sh_own = sum(m for _, m in r["_surprise_own"]) / 48.0
    sh_opp = sum(m for _, m in r["_surprise_opp"]) / 48.0
    return [1.0, sh_own, sh_opp, 1.0 if r["_role"] == "promoted" else 0.0, 1.0 if r["_role"] == "demoted" else 0.0,
            r["_dline"] / max(1.0, r["first_line"]),
            1.0 if (r.get("availability") or "") == "questionable" else 0.0,
            1.0 if (r.get("games_current") or 99) < 10 else 0.0]


NAMES = ["const", "unlisted teammate out (min/48)", "unlisted opp out (min/48)", "promoted to starter", "dropped to bench",
         "line move after first pricing", "listed questionable", "under 10 games"]
X = np.array([feats(r) for r in U])
gap = np.array([(r["line"] - r["projection_mean"]) / max(1.0, r["line"]) for r in U])
yres = np.array([(r["actual"] - r["projection_mean"]) / max(1.0, r["line"]) for r in U])
for lab, y in (("line − ours", gap), ("actual − ours", yres)):
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    res = y - X @ b
    se = np.sqrt(np.diag(np.linalg.inv(X.T @ X) * (res @ res) / (len(y) - X.shape[1])))
    say(f"- {lab} (n {len(y)}): " + "; ".join(f"{n} {c:+.3f} (t {c / s:+.1f})" for n, c, s in zip(NAMES[1:], b[1:], se[1:])))
# how much of the result the book's disagreement predicts, with and without the inputs
X2 = np.column_stack([np.ones(len(U)), gap])
b2, *_ = np.linalg.lstsq(X2, yres, rcond=None)
X3 = np.column_stack([X, gap])
b3, *_ = np.linalg.lstsq(X3, yres, rcond=None)
say(f"- actual − ours on (line − ours): slope {b2[1]:+.3f}; with the inputs above beside it: {b3[-1]:+.3f} "
    f"(1 = the book's number is right, 0 = ours is). The share of the book's edge the inputs explain: "
    f"{(b2[1] - b3[-1]) / b2[1] * 100 if b2[1] else float('nan'):.0f}%")

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "gap_info.md"), "w", encoding="utf-8") as f:
    f.write("\n".join(out) + "\n")
