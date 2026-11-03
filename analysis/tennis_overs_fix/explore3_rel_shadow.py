"""bp-rel-1 shadow (FREEZE_LOG 34) vs live on every graded BP priced play."""
from common import *

utf8()
rows = [r for r in pp_rows() if r["prop_type"] == "Break Points Won" and r["status"] == "graded"
        and r.get("p_side_rel") is not None and r.get("side")]
print("graded BP with rel shadow:", len(rows))


def score(rs, label):
    y = [1.0 if r["actual"] > r["line"] else 0.0 for r in rs]
    po_live = [r["p_over"] for r in rs]
    # p_side_rel is P(live side) under rel; convert to P(over)
    po_rel = [r["p_side_rel"] if r["side"] == "OVER" else 1 - r["p_side_rel"] for r in rs]
    b_live = mean([(p - t) ** 2 for p, t in zip(po_live, y)])
    b_rel = mean([(p - t) ** 2 for p, t in zip(po_rel, y)])
    ll = lambda ps: -mean([t * math.log(max(1e-4, p)) + (1 - t) * math.log(max(1e-4, 1 - p)) for p, t in zip(ps, y)])
    h_live = [hit("OVER" if p > 0.5 else "UNDER", r["line"], r["actual"]) for p, r in zip(po_live, rs)]
    h_rel = [hit("OVER" if p > 0.5 else "UNDER", r["line"], r["actual"]) for p, r in zip(po_rel, rs)]
    lv_over = sum(1 for p in po_live if p > 0.5)
    rl_over = sum(1 for p in po_rel if p > 0.5)
    print(f"  {label:22} n={len(rs):3} over-rate {mean(y):.3f} | LIVE mean P(over) {mean(po_live):.3f} Brier {b_live:.4f} LL {ll(po_live):.4f}"
          f" lean hit {fmt_rec(h_live)} (OVER leans {lv_over}) | REL mean P(over) {mean(po_rel):.3f} Brier {b_rel:.4f} LL {ll(po_rel):.4f}"
          f" lean hit {fmt_rec(h_rel)} (OVER leans {rl_over})")


score(rows, "ALL")
for t in ("ATP", "WTA"):
    score([r for r in rows if r["tour"] == t], t)
for lean in ("OVER", "UNDER"):
    score([r for r in rows if r["side"] == lean], f"live lean {lean}")
# what does the rel level look like vs live
print()
print("mean rel_level_live", mean([r.get("rel_level_live") for r in rows]), "rel_level", mean([r.get("rel_level") for r in rows]),
      "reliability", mean([r.get("rel_reliability") for r in rows]))
for t in ("ATP", "WTA"):
    rs = [r for r in rows if r["tour"] == t]
    print(t, "level_live", round(mean([r.get("rel_level_live") for r in rs]), 3), "level_rel", round(mean([r.get("rel_level") for r in rs]), 3),
          "R", round(mean([r.get("rel_reliability") for r in rs]), 3))
