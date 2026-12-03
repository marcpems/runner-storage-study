"""Maintainer utility. Resolve independent fresh locks from public packuments only."""
import concurrent.futures
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
SNAPSHOT = "2026-11-29T00:00:00.000Z"


def main():
    # Optional public metadata mirror (tarballs are never executed here). Final URLs
    # always use npmjs.org, whose bytes must match each recorded integrity.
    registry = sys.argv[1] if len(sys.argv) > 1 else "https://registry.npmjs.org/"
    root = HERE / ".lock-generation"
    out = HERE / "locks"
    out.mkdir(exist_ok=True)
    graph = {p["lock"]: p["specs"] for p in json.loads((HERE / "plans.json").read_bytes()).values()
             if "lock" in p}
    npm = Path(shutil.which("npm.cmd")).parent / "node_modules/npm/bin/npm-cli.js"
    def generate(pair):
        key, specs = pair
        dest = out / (key + ".json.gz")
        if dest.exists():
            return
        folder = root / key
        folder.mkdir(parents=True, exist_ok=True)
        dependencies = dict(spec.rsplit("@", 1) for spec in specs)
        pkg = dict(name="operation-sample", version="1.0.0", private=True, dependencies=dependencies)
        (folder / "package.json").write_text(json.dumps(pkg), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k.upper() in
               ("PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE")}
        env.update(HOME=str(root), USERPROFILE=str(root), TEMP=str(folder), TMP=str(folder),
                   npm_config_cache=str(root / "cache"), npm_config_userconfig=str(root / "empty.npmrc"),
                   npm_config_globalconfig=str(root / "empty-global.npmrc"))
        subprocess.run(["node", str(npm), "install", "--package-lock-only", "--ignore-scripts", "--legacy-peer-deps",
                        "--no-audit", "--no-fund", "--registry=" + registry, "--before=" + SNAPSHOT,
                        "--fetch-retries=1", "--loglevel=error"], env=env, cwd=folder, check=True, timeout=600,
                       stdout=subprocess.DEVNULL)
        lock = json.loads((folder / "package-lock.json").read_bytes())
        for path, v in lock["packages"].items():
            if not path or (v.get("inBundle") and not v.get("resolved")):
                continue
            url = v["resolved"]
            if registry == "https://r.cnpmjs.org/" and url.startswith("https://r2.cnpmjs.org/"):
                url = registry + url.removeprefix("https://r2.cnpmjs.org/")
            if url.startswith(registry):
                url = "https://registry.npmjs.org/" + url[len(registry):]
            if not url.startswith("https://registry.npmjs.org/") or not re.fullmatch(
                    r"sha(?:1|256|512)-[A-Za-z0-9+/=]+", v.get("integrity", "")):
                raise ValueError(f"{key}: unverified registry entry {path}")
            v["resolved"] = url
        dest.write_bytes(gzip.compress(json.dumps(lock, separators=(",", ":"), sort_keys=True).encode(),mtime=0))
        print("locked", key, specs, len(lock["packages"]), flush=True)

    failed = []
    with concurrent.futures.ThreadPoolExecutor(12) as executor:
        jobs = {executor.submit(generate, pair): pair for pair in graph.items()}
        for j in concurrent.futures.as_completed(jobs):
            try:
                j.result()
            except Exception as e:
                failed.append(jobs[j])
                print("failed", jobs[j], e, flush=True)
    if failed:
        raise SystemExit(f"{len(failed)} locks need attention")
    shutil.rmtree(root)


if __name__ == "__main__":
    main()
