"""Cold build adapter. Only prepare() accesses the network."""
import hashlib
import gzip
import ctypes
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import statistics
import subprocess
import sys
import time
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
TASKS_URL = ("https://raw.githubusercontent.com/marcpems/windows-node-perf-lab/"
             "46729b06fb39cb795293787e653c5e8b281bbbb5/project-operations/tasks.cjs")
TASKS_SHA = "107736dc012f31e7443dee4e6866687040b6d42748b32dee4ba1001996211953"
RELEASE = "v26.13.1"
NODE_ZIPS = {
    "x64": "e2edda75bfb089654705cf65a13b58933bfd5f57148e8ebda916f58a2474f1f7",
    "arm64": "181ebe431b90787113a9e4fc80d38ce86d37888a353a0386de44d2872e48cb97",
}
# The only non-registry dependencies. Preserve the commits named in upstream locks,
# but avoid Git+SSH, mutable branches and npm's Git prepare lifecycle.
GIT_DEPS = {
    "airplayer": ("webtorrent/airplayer", "2c0da53adea3799090e62ffae30fd5825d6ad423",
                  "sha512-u3G+g1j6LYlVGYtGd7LVX9IPWG6yVSyF5il49sGROTFzdsJJhTqxEPN8ZMpbogvfdsmJWNgB2hzs00haKwq62Q=="),
    "airplay-protocol": ("webtorrent/airplay-protocol", "a715752fc206ebbb8b2047573cdd81dded4970f5",
                         "sha512-kU6eZvFybms0NC8D/6G4lk/VWJKVDu7fbkfp2w3bm4TZ1vUaxvEIjA1MQ/ZyTXPCJdRRa1nSojL+mv/Pw9EDvw=="),
    "difflib": ("postlight/difflib.js", "32e8e38c7fcd935241b9baab71bb432fd9b166ed",
                "sha512-OG2C++3YYIzflFjA9irnexBs9eUS6KUOViAssV4oSo4W8HAl86TV+DoFYhdSXVaFd4z5htsM3zzs64WJybH4cQ=="),
}
REGISTRY = "https://registry.npmjs.org/"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load(p):
    return json.loads(p.read_bytes())


def save(p, data):
    p.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")


def download(url, dest, limit, checksum=None):
    # No user proxy/auth handlers, cookies, .netrc, or arbitrary redirect targets.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            raise ValueError("Unexpected redirect for a pinned source")

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    digest, size = hashlib.sha256(), 0
    with opener.open(url, timeout=90) as response, dest.open("xb") as out:
        for chunk in iter(lambda: response.read(1 << 20), b""):
            size += len(chunk)
            require(size <= limit, "Download exceeds expected bounds")
            digest.update(chunk)
            out.write(chunk)
    if checksum:
        require(digest.hexdigest() == checksum, "Downloaded archive failed SHA-256 verification")


def unpack(archive, dest, prefix, verify=False):
    seen = set()
    with zipfile.ZipFile(archive) as z:
        members, size = z.infolist(), 0
        require(len(members) <= 40000, "Too many archive members")
        for item in members:
            parts = item.filename.rstrip("/").split("/")
            require(parts[0] == prefix, "Unexpected archive prefix")
            require(all(p not in ("", ".", "..") and not p.endswith((".", " "))
                        and not re.search(r'[\\:<>"|?*\x00-\x1f]', p)
                        and not PureWindowsPath(p).is_reserved() for p in parts), "Unsafe archive path")
            if item.is_dir() or stat.S_ISLNK(item.external_attr >> 16):
                continue
            size += item.file_size
            require(len(parts) > 1 and size < 800 << 20, "Oversize archive")
            target = dest.joinpath(*parts[1:])
            if verify:
                seen.add(target)
                require(target.is_file() and not target.is_symlink() and target.stat().st_size == item.file_size,
                        "Unexpected cached runtime file")
                with z.open(item) as src, target.open("rb") as installed:
                    for block in iter(lambda: src.read(1 << 20), b""):
                        require(installed.read(len(block)) == block, "Corrupt cached runtime")
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(item) as src, target.open("xb") as out:
                    shutil.copyfileobj(src, out)
    if verify:
        require(seen == {p for p in dest.rglob("*") if not p.is_dir()}, "Unexpected cached runtime contents")


def install_runtime(runtime, arch):
    prefix = f"node-{RELEASE}-win-{arch}"
    cache = runtime.parent
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / (prefix + ".zip")
    if not archive.exists():
        partial = archive.with_suffix(f".{os.getpid()}.part")
        try:
            download(f"https://nodejs.org/dist/{RELEASE}/{prefix}.zip", partial, 120 << 20, NODE_ZIPS[arch])
            partial.replace(archive)
        finally:
            partial.unlink(missing_ok=True)
    require(hashlib.sha256(archive.read_bytes()).hexdigest() == NODE_ZIPS[arch], "Runtime cache hash mismatch")
    if runtime.exists():
        unpack(archive, runtime, prefix, verify=True)
    else:
        staging = runtime.with_name(runtime.name + f".{os.getpid()}.part")
        staging.mkdir()
        try:
            unpack(archive, staging, prefix)
            staging.rename(runtime)
        finally:
            if staging.exists():
                shutil.rmtree(staging)


def environment(base, runtime):
    env = {k: os.environ[k] for k in ("SystemRoot", "SystemDrive", "COMSPEC", "WINDIR",
                                     "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "PATHEXT")
           if k in os.environ}
    system = Path(os.environ["SystemRoot"])
    cache = Path(os.environ.get("npm_config_cache", str(base / "npm-cache")))
    require(cache.is_absolute(), "npm cache must be absolute")
    home = cache.parent / "node-study-home"
    # Preserve the experimental TEMP and package-cache placement, not user credentials.
    env.update(PATH=os.pathsep.join(map(str, (runtime, system / "System32", system))),
               HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "roaming"),
               LOCALAPPDATA=str(home / "local"), XDG_CONFIG_HOME=str(home), CI="true",
               TEMP=os.environ.get("TEMP", str(home / "temp")),
               TMP=os.environ.get("TMP", str(home / "temp")),
               TMPDIR=os.environ.get("TMPDIR", os.environ.get("TEMP", str(home / "temp"))),
               npm_config_cache=str(cache),
               npm_config_userconfig=str(home / "empty.npmrc"),
               npm_config_globalconfig=str(home / "empty-global.npmrc"),
               npm_config_registry=REGISTRY, npm_config_update_notifier="false",
               npm_config_audit="false", npm_config_fund="false", npm_config_ignore_scripts="true",
               GIT_CONFIG_GLOBAL="NUL", GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
               DO_NOT_TRACK="1", NO_COLOR="1")
    return env


def run(argv, cwd, env, timeout):
    # Capturing avoids interpreting third-party stdout as Actions workflow commands.
    result = subprocess.run(argv, cwd=cwd, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=timeout, check=False)
    if result.returncode:
        raise RuntimeError(f"Child failed ({result.returncode}): {result.stdout[-1800:]!r}")
    return result.stdout.strip()


def subset_lock(lock, specs):
    """Keep the original installed locations and transitive versions for two build tools."""
    packages = lock["packages"]
    direct = dict(spec.rsplit("@", 1) for spec in specs)
    manifest = dict(name="public-build-substep", version="1.0.0", private=True, dependencies=direct)
    selected = {"": dict(manifest)}
    for name, version in direct.items():
        require(packages["node_modules/" + name]["version"] == version, "Substep version mismatch")

    def take(key):
        if key in selected:
            return
        v = selected[key] = packages[key]
        for dep in {**v.get("dependencies", {}), **v.get("optionalDependencies", {})}:
            parent = key
            while True:
                candidate = (parent + "/" if parent else "") + "node_modules/" + dep
                if candidate in packages:
                    take(candidate)
                    break
                require(parent, f"Missing locked dependency: {dep}")
                parent = parent.rsplit("/node_modules/", 1)[0] if "/node_modules/" in parent else ""

    for dep in direct:
        take("node_modules/" + dep)
    return manifest, dict(name=manifest["name"], version=manifest["version"], lockfileVersion=3,
                          requires=True, packages=selected)


def validate_lock(lock, pkg):
    locked = lock["packages"]
    replacements = {}
    for key, value in locked.items():
        if not key:
            continue
        url = value.get("resolved", "")
        if value.get("inBundle") and not url:
            continue
        if url.startswith(REGISTRY) and re.fullmatch(r"sha(?:1|256|384|512)-[A-Za-z0-9+/=]+", value.get("integrity", "")):
            continue
        name = key.split("/node_modules/")[-1].removeprefix("node_modules/")
        require(name in GIT_DEPS, f"Unverified dependency: {key}")
        repo, sha, integrity = GIT_DEPS[name]
        require(url == f"git+ssh://git@github.com/{repo}.git#{sha}", f"Unverified Git dependency: {name}")
        replacements[name] = value["resolved"] = f"https://codeload.github.com/{repo}/tar.gz/{sha}"
        value["integrity"] = integrity
    for item in [pkg, *locked.values()]:
        for group in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
            for name, spec in item.get(group, {}).items():
                if name in replacements and spec.startswith("github:"):
                    item[group][name] = replacements[name]
    lock["lockfileVersion"] = 3
    lock.pop("dependencies", None)


def fetch_files(prefix, dest, names):
    require(len(names) <= 22, "Too many source files")
    for name in names:
        require(re.fullmatch(r"[@\w./-]+", name) and not name.startswith("/")
                and all(part not in ("", ".", "..") for part in name.split("/")), "Invalid source path")
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        download(prefix + "/" + name, target, 4 << 20)


def write_module(path, obj):
    path.write_text("module.exports=" + json.dumps(obj), encoding="utf-8")


def fixtures(src):
    names = [f"v{i}" for i in range(80)]
    imports = [f'import {{v as {name}}} from "./part{i}.js";' for i, name in enumerate(names)]
    (src / "index.js").write_text("\n".join(imports) + '\nconsole.log("result-token",' +
                                 "+".join(names) + ");", encoding="utf-8")
    for i in range(80):
        (src / f"part{i}.js").write_text(f"export const v={i};", encoding="utf-8")


def prepare(base, src, runtime, arch, entry, plan):
    base.mkdir(exist_ok=False)
    src.mkdir()
    install_runtime(runtime, arch)
    env = environment(base, runtime)
    (Path(env["HOME"]) / "temp").mkdir(parents=True, exist_ok=True)
    node = runtime / "node.exe"
    require(run([node, "-p", "process.version+' '+process.arch"], base, env, 20).decode()
            == RELEASE + " " + arch, "Native runtime verification failed")
    repo = entry["source"].removeprefix("https://github.com/")
    sha = entry["revision"]
    require(re.fullmatch(r"[\w.-]+/[\w.-]+", repo) and re.fullmatch(r"[a-f0-9]{40}", sha),
            "Invalid source pin")
    prefix = f"https://raw.githubusercontent.com/{repo}/{sha}"
    install = src
    if "sha256" in plan:
        install = src / "checkout"
        install.mkdir()
        archive = base / "source.zip"
        download(f"https://codeload.github.com/{repo}/zip/{sha}", archive, 100 << 20, plan["sha256"])
        unpack(archive, install, repo.split("/")[1] + "-" + sha)
        archive.unlink()
        pkg, lock = load(install / "package.json"), load(install / "package-lock.json")
        write_module(src / "build-operation.cjs", plan)
    elif "lock" in plan:
        source = plan.get("sourceTask")
        if source:
            fetch_files(prefix, src, source["files"])
            write_module(src / "source-operation.cjs", source)
            if source.get("jestSpies"):
                (src / "test-spies.mjs").write_text("import {vi} from 'vitest';globalThis.jest=vi;", encoding="utf-8")
        lock = json.loads(gzip.decompress((HERE / "locks" / (plan["lock"] + ".json.gz")).read_bytes()))
        pkg = dict(lock["packages"][""], private=True)
        require(pkg.get("dependencies", {}) == dict(s.rsplit("@", 1) for s in plan["specs"]),
                "Package lock does not match the direct pinned specs")
        if source and source.get("imports"):
            pkg["imports"] = source["imports"]
        if entry["id"] in ("node-webpack", "node-vite"):
            fixtures(src)
    else:
        chromium = entry["id"] == "node-webui-minifier"
        lockfile = ("third_party/node/" if chromium else "") + "package-lock.json"
        fetch_files(prefix, src, [*plan["files"], lockfile])
        pkg, lock = subset_lock(load(src / lockfile), plan["packages"])
    validate_lock(lock, pkg)
    save(install / "package.json", pkg)
    save(install / "package-lock.json", lock)
    (install / ".npmrc").unlink(missing_ok=True)
    run([node, runtime / "node_modules/npm/bin/npm-cli.js", "ci", "--registry=" + REGISTRY,
         "--legacy-peer-deps", "--include=dev", "--ignore-scripts", "--no-audit", "--no-fund"],
        install, env, 900)
    download(TASKS_URL, src / "tasks.cjs", 100000, TASKS_SHA)
    save(base / "ready.json", dict(id=entry["id"], revision=sha, arch=arch, runtime=str(runtime)))


def build(base, src, arch, entry, plan):
    ready = base / "ready.json"
    state = load(ready)
    require((state["id"], state["revision"], state["arch"]) == (entry["id"], entry["revision"], arch),
            "Mismatched preparation")
    ready.rename(base / "started.json")
    runtime = Path(state["runtime"])
    env = environment(base, runtime)
    env.update(npm_config_offline="true")
    node = runtime / "node.exe"
    require(not (src / "metrics.json").exists(), "Stale validation result")
    samples = []
    for mode in ["warm", *(["time"] * (3 if "argv" in plan else 5))]:
        (src / "metrics.json").unlink(missing_ok=True)
        started = time.perf_counter_ns()
        run([node, "tasks.cjs", entry["id"].removeprefix("node-"), mode], src, env, 360)
        elapsed = (time.perf_counter_ns() - started) / 1e9
        metrics = load(src / "metrics.json")
        require(metrics["version"] == RELEASE and metrics["arch"] == arch and metrics["ms"] > 0,
                "Missing operation timing or native execution proof")
        if "sourceTask" in plan and plan["sourceTask"]["runner"] != "api":
            require(metrics.get("passedCases", 0) > 0, "Upstream test subset passed no cases")
        if mode == "time":
            samples.append(elapsed)
    timing = os.environ.get("STUDY_TIMING_FILE")
    if timing:
        Path(timing).write_text(f"{statistics.median(samples):.9f}\n", encoding="ascii")


def main(phase, workload, root):
    root = Path(root)
    require(root.is_absolute() and root.is_dir(), "Root must be an existing absolute directory")
    entries = [r for r in load(HERE / "manifest.json") if r["id"] == workload]
    require(len(entries) == 1, "Unknown workload")
    require(os.name == "nt", "Requires Windows x64 or arm64")
    # An emulated Python process can report its own architecture, not the native OS.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    process, native = ctypes.c_ushort(), ctypes.c_ushort()
    require(kernel.IsWow64Process2(ctypes.c_void_p(-1), ctypes.byref(process), ctypes.byref(native)),
            "Cannot determine native OS architecture")
    arch = {0x8664: "x64", 0xAA64: "arm64"}.get(native.value)
    require(arch in NODE_ZIPS, "Unsupported native OS architecture")
    base = root.resolve() / workload
    entry, plan, src = entries[0], load(HERE / "plans.json")[workload], base / "src"
    if phase == "prepare":
        # A fixed executable path, even between independent work roots or suite shards.
        tools = Path(os.environ.get("RUNNER_TOOL_CACHE") or os.environ["LOCALAPPDATA"])
        require(tools.is_absolute(), "Tool cache must be absolute")
        runtime = tools / "public-node-storage-archives" / f"node-{RELEASE}-win-{arch}"
        prepare(base, src, runtime, arch, entry, plan)
    elif phase == "build":
        build(base, src, arch, entry, plan)
    else:
        raise ValueError("Unknown phase")


if __name__ == "__main__":
    main(*sys.argv[1:])
