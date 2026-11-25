"""CS2 v1 byte-identity (11/24): the live v1 projection from the code at
f3c03eb (E:\\baseline\\backend) and from the esports agent's 04e570d (its
worktree), on the same store copy. usage: py cs2_v1_identity.py <backend_root> <out.json>"""
import json
import os
import shutil
import sys
import tempfile
import time

root, out_path = sys.argv[1], sys.argv[2]
src = r"E:\baseline\.claude\worktrees\agent-a0d984a334d4ce455\backend\esports\cs2\_data\cs2_prod2.sqlite"
tmp = os.path.join(tempfile.mkdtemp(), "cs2.sqlite")
shutil.copy(src, tmp)                                   # each run reads its own copy; the source is never written
os.environ["ESPORTS_DB_URL"] = "sqlite:///" + tmp.replace("\\", "/")
os.environ.pop("CS2_STRUCTURE", None)
sys.path.insert(0, root)
from esports.cs2 import service, store  # noqa: E402

t0 = time.time()
ctx = service.context(force=True)
t_ctx = time.time() - t0
players = sorted(ctx["by_player"].items(), key=lambda kv: -len(kv[1]))[:40]
id2nick = {p["id"]: p.get("nickname") for p in store.players()}
res = {}
t0 = time.time()
for pid, rows in players:
    nick = id2nick.get(pid)
    if not nick:
        continue
    opp = None
    for r in reversed(rows):
        if r.get("opponent_id") is not None:
            opp = service._team_name(ctx, r["opponent_id"])
            break
    for market, line in (("kills_m1", 15.5), ("hs_m1", 7.5), ("kills_m12", 31.5), ("hs_m12", 15.5)):
        pr = service.project(nick, market, line, opponent=opp)
        res[f"{nick}|{market}"] = {k: pr.get(k) for k in ("projection", "projection_mean", "p_over", "p_under",
                                                           "lean", "confidence", "model_version")} if pr else {}
t_proj = time.time() - t0
json.dump({"ctx_seconds": round(t_ctx, 2), "proj_seconds": round(t_proj, 2), "n": len(res), "res": res},
          open(out_path, "w"), indent=0, sort_keys=True)
print(f"{root}: context {t_ctx:.2f}s, {len(res)} projections in {t_proj:.2f}s")
