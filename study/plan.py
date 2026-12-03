import json
import os
from pathlib import Path

suite = os.environ["SUITE"]
blocks, shards = int(os.environ["BLOCKS"]), int(os.environ["SHARDS"])
if not (1 <= blocks <= 5 and 1 <= shards <= 24):
    raise ValueError("Expected 1-5 blocks and 1-24 shards")
groups = [[]]
if suite != "probe":
    if suite not in ("node", "other"):
        raise ValueError(suite)
    ids = [row["id"] for row in json.loads(Path(suite, "manifest.json").read_text(encoding="utf-8-sig"))]
    requested = set(filter(None, os.environ["IDS"].split(",")))
    if requested.difference(ids) or len(ids) != len(set(ids)) or not ids:
        raise ValueError("Unknown ID, empty manifest or duplicate project")
    ids = [i for i in ids if not requested or i in requested]
    groups = [ids[n::shards] for n in range(min(shards, len(ids)))]
else:
    blocks = 1
rows = [dict(runner=r, block=b, shard=s, ids=",".join(g))
        for r in ("windows-2025", "windows-11-arm")
        for b in range(blocks) for s, g in enumerate(groups)]
with open(os.environ["GITHUB_OUTPUT"], "a") as out:
    print("matrix=" + json.dumps({"include": rows}, separators=(",", ":")), file=out)
