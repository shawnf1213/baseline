"""What production's availability.injuries() returns right now (ESPN public
GET, no auth): how many players per team, how many OUT, and whether the team
field is filled. Saves the raw report to injuries_now.json."""
import collections
import json
import os

import _env
from nfl import availability as av

inj = av.injuries()
print("entries:", len(inj))
teams = collections.Counter(v.get("team") for v in inj.values())
print("team field:", dict(sorted(teams.items(), key=lambda kv: -kv[1])[:40]))
st = collections.Counter(v.get("status") for v in inj.values())
print("statuses:", dict(st))
outs = {t: len(av.out_keys(t, inj)) for t in teams}
print("out_keys per team:", outs)
with open(os.path.join(_env.HERE, "injuries_now.json"), "w", encoding="utf-8") as f:
    json.dump(inj, f)
