"""Use the same regular file/path, volume, policy and process-temp settings in each pair."""
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import subprocess
import time

roots = [Path(f"{d}:\\study\\work\\node-react\\src") for d in "RS"]
runtime = Path(json.loads((roots[0].parent/"ready.json").read_bytes())["runtime"])
node = runtime/"node.exe"
npm = runtime/"node_modules"/"npm"/"bin"/"npm-cli.js"
api = c.WinDLL("api-ms-win-core-file-l2-1-4.dll", use_last_error=True).GetFileInformationByName
api.argtypes = [w.LPCWSTR, c.c_int, c.c_void_p, w.DWORD]
api.restype = w.BOOL
attrs = c.WinDLL("kernel32", use_last_error=True).GetFileAttributesW
attrs.argtypes, attrs.restype = [w.LPCWSTR], w.DWORD
buf = c.create_string_buffer(104)  # FILE_STAT_BASIC_INFORMATION in libuv
records = []
os.environ.update(npm_config_update_notifier="false", npm_config_audit="false",
                  npm_config_cache=r"C:\matched-storage-temp\probe\npm-cache")
for i, op in enumerate(("native-stat", "native-attributes", "node-stat", "node-exists",
                        "node-open-read-close", "node-read-held-fd", "npm-ls")):
    for pair in range(-1, 7):
        order = (i + pair + int(os.environ["BLOCK"])) % 2
        for side in (order, 1-order):
            root = roots[side]
            for missing in ([False, True] if op in ("native-stat","native-attributes","node-stat","node-exists") else [False]):
                path = str(root / ("absent-file" if missing else "tasks.cjs"))
                n = 4000
                err = 0
                if op.startswith("native"):
                    start = time.perf_counter_ns()
                    for _ in range(n):
                        ok = bool(api(path, 3, buf, len(buf))) if op=="native-stat" else attrs(path)!=0xffffffff
                        if not ok:
                            err = c.get_last_error()
                        if ok == missing or (not ok and err != 2):
                            raise OSError(err, f"Unexpected {op} result for {path}")
                    ms = (time.perf_counter_ns()-start)/1e6
                else:
                    flag = str(not missing).lower()
                    js = "const f=require('fs'),p=process.argv[1];"
                    if op == "node-stat":
                        body = f"if(Boolean(f.statSync(p,{{throwIfNoEntry:false}}))!=={flag})throw Error()"
                    elif op == "node-exists":
                        body = f"if(f.existsSync(p)!=={flag})throw Error()"
                    elif op in ("node-open-read-close","node-read-held-fd"):
                        js += "const buf=Buffer.alloc(4096);"
                        if op == "node-open-read-close":
                            body = "const fd=f.openSync(p,'r');if(f.readSync(fd,buf,0,4096,0)!==4096)throw Error();f.closeSync(fd)"
                        else:
                            js += "const fd=f.openSync(p,'r');"
                            body = "if(f.readSync(fd,buf,0,4096,0)!==4096)throw Error()"
                    if op == "npm-ls":
                        n = 1
                        start = time.perf_counter_ns()
                        cp = subprocess.run([node, npm, "ls","--depth=0","--offline","--json"], cwd=root,
                                            capture_output=True, check=True)
                        ms = (time.perf_counter_ns()-start)/1e6
                        assert "react" in json.loads(cp.stdout)["dependencies"]
                    else:
                        js += f"const t=process.hrtime.bigint();for(let i=0;i<{n};i++){{{body}}}console.log(Number(process.hrtime.bigint()-t)/1e6)"
                        ms = float(subprocess.check_output([node,"-e",js,path],cwd=root))
                if pair >= 0:
                    records.append(dict(op=op,missing=missing,pair=pair,fs=("NTFS","ReFS")[side],
                                        n=n,ms=ms,error=err))
    Path("evidence/paths.json").write_text(json.dumps(records))
