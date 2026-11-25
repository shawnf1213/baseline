"""Merge the 11/02 stat corpus with the 10/15+ pull (newer row wins per event)."""
import json, sys
OLD = r"D:\claude-tmp\claude\E--claude-tennis-app\e8d667b1-a1a0-4c03-a151-233c281e0f94\scratchpad\tof\stat_corpus.jsonl"
NEW, OUT = sys.argv[1], sys.argv[2]
rows = {}
for path in (OLD, NEW):
    for line in open(path, encoding="utf-8"):
        r = json.loads(line)
        rows[r["e"]] = line
with open(OUT, "w", encoding="utf-8") as fh:
    for e in sorted(rows):
        fh.write(rows[e] if rows[e].endswith("\n") else rows[e] + "\n")
print("merged rows", len(rows))
