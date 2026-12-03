"""Publish a real shipping component, then isolate staging into an empty output."""
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import time

pin = "d1eb12d4b115c301201de27d667284e1a80f2ab5"
rid = "win-" + os.environ["RUNNER_ARCH"].lower()
out = Path("evidence").resolve()
temp = Path(r"C:\matched-storage-temp\publish")
temp.mkdir(parents=True, exist_ok=True)
os.environ.update(TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp), DOTNET_CLI_TELEMETRY_OPTOUT="1",
                  DOTNET_NOLOGO="1", DOTNET_CLI_HOME=str(temp / "dotnet"))
project = r"Runner.Listener\Runner.Listener.csproj"
args = [project, "-r", rid, "-p:PackageRuntime="+rid, "-p:Version=2.338.2",
        "-p:NuGetAudit=false", "-p:RuntimeIdentifiers="+rid, "-p:UseSharedCompilation=false"]


def run(cmd, cwd=None):
    p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    if p.returncode:
        raise RuntimeError(f"{cmd}: {p.stdout[-8000:]!r}")
    return p.stdout.decode(errors="replace").strip()


def inspect(directory, refs):
    files = sorted(p for p in directory.rglob("*") if p.is_file())
    shared = allocated = total = 0
    signature = {}
    for p in files:
        size = p.stat().st_size
        total += size
        signature[p.relative_to(directory).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
        if not refs or not size:
            continue
        txt = run(["fsutil", "file", "queryExtentsAndRefCounts", str(p)])
        ext = re.findall(r"VCN:\s*0x(\w+)\s+Clusters:\s*0x(\w+).*?Ref:\s*0x(\w+)", txt)
        if not ext and size >= 4096:
            raise ValueError(f"No extent evidence for {p}: {txt}")
        for start, n, ref in ext:
            if int(ref, 16) > 1:
                allocated += int(n, 16)*4096
                shared += max(0, min(int(n, 16)*4096, size-int(start, 16)*4096))
    return signature, dict(files=len(files), bytes=total, sharedLogicalBytes=shared, sharedAllocatedBytes=allocated)


roots = [Path(f"{d}:\\study\\listener") for d in "RS"]
dirs = roots if int(os.environ["BLOCK"]) % 2 == 0 else roots[::-1]
src = Path(os.environ["RUNNER_TEMP"]) / "runner-source"
run(["git", "init", "-q", str(src)])
run(["git", "fetch", "-q", "--depth=1", "https://github.com/actions/runner.git", pin], src)
run(["git", "checkout", "-q", "--detach", "FETCH_HEAD"], src)
assert run(["git", "rev-parse", "HEAD"], src) == pin
rows = []
for root in dirs:
    root.mkdir(parents=True)
    run(["git", "clone", "--quiet", "--no-hardlinks", str(src), str(root/"repo")])
    cwd = root/"repo"/"src"
    os.environ["NUGET_PACKAGES"] = str(root/"packages")
    sdk = run(["dotnet", "--version"], cwd)
    run(["dotnet", "msbuild", "dir.proj", "-t:GenerateConstant", "-p:PackageRuntime="+rid,
         "-p:RunnerVersion=2.338.2"], cwd)
    run(["dotnet", "restore", *args], cwd)
    for phase in ["clean-publish", "stage-only-1", "stage-only-2", "stage-only-3"]:
        directory = root / phase
        cmd = ["dotnet", "publish", *args, "-c", "Release", "--no-restore", "-o", str(directory)]
        if phase != "clean-publish":
            cmd.append("--no-build")
        start = time.perf_counter()
        run(cmd, cwd)
        seconds = time.perf_counter() - start
        # Inspect sharing before the next stage can increase reference counts.
        signature, meta = inspect(directory, root.drive == "S:" and phase in ("clean-publish", "stage-only-1"))
        assert run([str(directory/"Runner.Listener.exe"), "--version"], directory) == "2.338.2"
        if phase == "clean-publish":
            expected = signature
        elif signature != expected:
            raise ValueError("Restaging changed file contents")
        rows.append(dict(fs="NTFS" if root.drive=="R:" else "ReFS", phase=phase, seconds=seconds,
                         sdk=sdk, rid=rid, **meta))
        (out/"publish.json").write_text(json.dumps(rows))
