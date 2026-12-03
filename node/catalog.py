"""Rebuild public workload metadata from immutable upstream definitions (no auth)."""
import json
import hashlib
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
LAB = "https://github.com/marcpems/windows-node-perf-lab"
REV = "46729b06fb39cb795293787e653c5e8b281bbbb5"
BASE = LAB + "/tree/" + REV + "/project-operations"
RAW = "https://raw.githubusercontent.com/marcpems/windows-node-perf-lab/" + REV
ARCHIVES = {
    "build-drawdb": "2d4b17e4fc4d189dc9942cb72ded88b8d96c60d73621bf247a15bf3ee12e0235",
    "build-uptime-kuma": "fb7bce6369dbeb4c7f6800d3a0fdb117b29f1a0283b5c0f3451fe1acbe9eb9e4",
    "build-webtorrent-desktop": "d83b9a47578970ea2c2891212f30f577b96d0145f4e4658e694d488579885701",
    "build-caprine": "2e9dc75fb8ca2912c2d58aa405706eeb958a073cc0967f33bb9af63e7c79d093",
    "build-fluent-processes": "33d480f879f3f9f8b4789f6f88b906a85b569841f81cb02cca6a2d723a94d008",
    "build-darkreader": "4acda2b7ab8ba0bb594223141e120ec8555b91de3a15fcf41ee1185a994603aa",
}
SUBSTEPS = {"build-fluent-processes", "zy-templates", "webui-minifier"}
PACKAGE_TARGETS = {
    "react": "react/react", "vue2": "vuejs/vue", "n8n": "n8n-io/n8n", "bootstrap": "twbs/bootstrap",
    "next": "vercel/next.js", "nodecore": "nodejs/node", "three": "mrdoob/three.js", "tauri": "tauri-apps/tauri",
    "typescript": "microsoft/TypeScript", "axios": "axios/axios", "angular": "angular/angular",
    "antd": "ant-design/ant-design", "mui": "mui/material-ui", "tailwind": "tailwindlabs/tailwindcss",
    "mermaid": "mermaid-js/mermaid", "svelte": "sveltejs/svelte", "vite": "vitejs/vite", "nestjs": "nestjs/nest",
    "express": "expressjs/express", "echarts": "apache/echarts", "chart": "chartjs/Chart.js",
    "webpack": "webpack/webpack", "astro-site": "withastro/astro", "socketio": "socketio/socket.io",
    "router": "remix-run/react-router", "vue3": "vuejs/core", "ionic": "ionic-team/ionic-framework",
    "prettier": "prettier/prettier", "tanquery": "TanStack/query", "prisma": "prisma/orm",
    "monaco": "microsoft/monaco-editor", "jest": "jestjs/jest", "babel": "babel/babel",
    "parcel": "parcel-bundler/parcel", "pm2": "Unitech/pm2", "yarn": "yarnpkg/yarn", "trpc": "trpc/trpc",
    "fastify": "fastify/fastify", "pnpm": "pnpm/pnpm", "typeorm": "typeorm/typeorm", "remix": "remix-run/remix",
    "sequelize": "sequelize/sequelize", "tantable": "TanStack/table", "mongoose": "Automattic/mongoose",
    "red": "node-red/node-red", "vitepress": "vuejs/vitepress", "vitest": "vitest-dev/vitest",
    "jupyter": "jupyterlab/jupyterlab",
}
EXTRAS = {
    "astro": "Replaced package task; astro-site selects the checked site operation.",
    "supabase": "Companion package; a first-party docs test is the selected operation.",
    "locale-twinkle-zh": "Supplementary locale check, not a separate catalog target.",
    "format-catalogs": "Supplementary formatter check, not a separate catalog target.",
    "build-fluent-reader": "Full renderer build not matched across architectures; selected main/preload substep instead.",
    "build-zy-player": "Complete bundle needs Electron installation; selected template compilation instead.",
}


def main():
    manifest, plans, records = [], {}, []
    for group in ("builds", "packages", "sources"):
        url = f"{RAW}/project-operations/{group}.json"
        with urlopen(url, timeout=30) as f:
            data = json.load(f)
        for op, value in data.items():
            if op in EXTRAS:
                continue
            kind = ("build-substep" if op in SUBSTEPS else
                    "checkout-build" if group == "builds" else
                    "runtime-self-test" if op == "nodecore" else
                    "package-proxy" if group == "packages" else
                    "upstream-unit-subset" if op.startswith("unit-") else "source-feature")
            key = "node-" + op
            row = dict(operation=op, kind=kind, id=key, reason=None)
            if group == "packages":
                row["packages"] = value
                row["target"] = PACKAGE_TARGETS[op]
            else:
                row.update(source="https://github.com/" + value["repo"], revision=value["sha"])
                row["target"] = value["repo"]
                if group == "sources":
                    row["task"] = value.get("test") or value["operation"]
            manifest.append(dict(id=key, cohort="node", source=row.get("source", LAB), revision=row.get("revision", REV)))
            if group == "builds":
                plans[key] = {k: value[k] for k in ("argv", "clean", "outputs")}
                plans[key]["sha256"] = ARCHIVES[op]
            elif op in SUBSTEPS:
                plans[key] = dict(files=value["files"], packages=value["packages"])
            else:
                if group == "sources":
                    tool = ([] if value["runner"] == "node" and not any(
                        f.endswith((".ts", ".mts", ".cts", ".tsx")) for f in value["files"])
                        else ["tsx@4.20.6"] if value["runner"] in ("api", "node") else ["vitest@3.2.4"])
                    specs = [*tool, *value["packages"]]
                    plans[key] = dict(sourceTask=value)
                else:
                    specs = value
                    plans[key] = {}
                specs = sorted(specs)
                keyhash = hashlib.sha256(json.dumps(specs, separators=(",", ":")).encode()).hexdigest()[:20]
                plans[key].update(specs=specs, lock=keyhash)
            records.append(row)
    if len({r["operation"] for r in records}) != 149 or len(manifest) != 149:
        raise ValueError("Unexpected public workload selection")
    coverage = dict(corpusSize=149, publicCatalog=BASE, completeCheckoutBuilds=5, buildSubsteps=3,
                    upstreamUnitSubsets=88, sourceFeatures=5, packageProxies=47, runtimeSelfTests=1,
                    syntheticControlsIncluded=0, excludedAlternatives=EXTRAS,
                    targets=sorted(records, key=lambda x: x["operation"]))
    for name, value in (("coverage", coverage), ("manifest", sorted(manifest, key=lambda x: x["id"])),
                        ("plans", dict(sorted(plans.items())))):
        (HERE / (name + ".json")).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
