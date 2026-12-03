"""Paired workload decomposition. No changes to image policy or system counters."""
import json
import os
from pathlib import Path
import statistics
import subprocess
import time

src = [Path(f"{drive}:\\study\\work\\node-react\\src") for drive in "RS"]
runtime = Path(json.loads((src[0].parent / "ready.json").read_bytes())["runtime"]) / "node.exe"
assert runtime == Path(json.loads((src[1].parent / "ready.json").read_bytes())["runtime"]) / "node.exe"
timer = "const t=process.hrtime.bigint();"
end = ";console.log(JSON.stringify({ms:Number(process.hrtime.bigint()-t)/1e6}))"
ops = {
    "empty": [str(runtime), "-e", timer + end],
    "stat-existing": [str(runtime), "-e", "const f=require('fs');" + timer +
                      "for(let i=0;i<20000;i++)f.statSync('tasks.cjs')" + end],
    "stat-missing": [str(runtime), "-e", "const f=require('fs');" + timer +
                     "for(let i=0;i<20000;i++)f.statSync('absent-'+(i%100),{throwIfNoEntry:false})" + end],
    "open-read-close": [str(runtime), "-e", "const f=require('fs');" + timer +
                        "for(let i=0;i<2000;i++)f.readFileSync('tasks.cjs')" + end],
    "load-react": [str(runtime), "-e", timer + "require('react')" + end],
    "react-survey": [str(runtime), "tasks.cjs", "react", "time"],
}
records = []
for idx, (name, args) in enumerate(ops.items()):
    for pair in range(-1, 12):
        order = (pair + idx + int(os.environ["BLOCK"])) % 2
        for side in (order, 1-order):
            root = src[side]
            started = time.perf_counter_ns()
            p = subprocess.run(args, cwd=root, capture_output=True, check=True, timeout=90)
            wall = (time.perf_counter_ns()-started)/1e6
            inner = json.loads((root / "metrics.json").read_bytes() if name == "react-survey" else p.stdout)["ms"]
            if pair >= 0:
                records.append(dict(op=name, fs=("NTFS","ReFS")[side], pair=pair, wall_ms=wall, inner_ms=inner))
Path("evidence/mechanisms.json").write_text(json.dumps(records))
