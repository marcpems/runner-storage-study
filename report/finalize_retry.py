"""Reconcile the published first attempt and its single missing Mermaid quartet."""
import argparse
import json
import subprocess
from pathlib import Path
import sys
import zipfile

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("first", type=Path, help="first attempt's extracted downloaded/ directory")
p.add_argument("retry", type=Path, help="retried Arm block 1, shard 4 artifact directory")
p.add_argument("output", type=Path, help="new directory for selected observations and report")
a = p.parse_args()
selected = a.output / "selected"
selected.mkdir(parents=True, exist_ok=False)
project = "node-mermaid"
old = "observations-node-windows-11-arm-1-4-1"
files = sorted(a.first.glob("*/observations.json"))
if len(files) != 208:
    raise ValueError(f"Expected 208 first-attempt artifacts, got {len(files)}")
for path in files + [a.retry / "observations.json"]:
    obj = json.loads(path.read_text(encoding="utf-8-sig"))
    if path.parent.name == old or path.parent == a.retry:
        original = path.parent.name == old
        rows = [r for r in obj["records"] if r["id"] == project]
        if obj["arch"] != "ARM64" or obj["block"] != 1 or len(rows) != 4:
            raise ValueError("Unexpected repair target")
        if original != any(r["status"] != "ok" for r in rows):
            raise ValueError("Original quartet must be incomplete and replacement complete")
        obj["records"] = [r for r in obj["records"] if r["id"] != project] if original else rows
    dst = selected / path.parent.name
    dst.mkdir()
    (dst / "observations.json").write_text(json.dumps(obj), encoding="utf-8")
    (dst / "inventory.json").write_bytes((path.parent / "inventory.json").read_bytes())
out = a.output / "results"
subprocess.run([sys.executable, str(Path(__file__).with_name("analyze.py")), "--input", str(selected),
                "--output", str(out), "--final", "--expected-blocks", "4"], check=True)
with zipfile.ZipFile(out / "selected-observations.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for path in sorted(selected.rglob("*.json")):
        z.write(path, path.relative_to(selected))
