import json, sys
OLD, NEW, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
rows = {}
for path in (OLD, NEW):
    for line in open(path, encoding="utf-8"):
        r = json.loads(line)
        rows[r["e"]] = line if line.endswith("\n") else line + "\n"
with open(OUT, "w", encoding="utf-8") as fh:
    for e in sorted(rows):
        fh.write(rows[e])
print("merged rows", len(rows))
