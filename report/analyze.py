"""Analyze matched Windows runner timing artifacts. Python 3.9+, no dependencies."""

import argparse
import csv
import json
import math
import os
import re
import statistics
import sys
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
MODES = (("NTFS", "C"), ("NTFS", "D"), ("ReFS", "C"), ("ReFS", "D"))
MODE_NAMES = ["NTFS/C", "NTFS/D", "ReFS/C", "ReFS/D"]
EXPECTED = {"x64": "windows-2025", "arm64": "windows-11-arm"}
SENSITIVITY_USD_PER_MINUTE = 0.01
EFFECTS = (
    ("Base FS (TEMP C)", 0, 2),
    ("TEMP C→D on NTFS", 0, 1),
    ("TEMP C→D on ReFS", 2, 3),
    ("FS with TEMP D", 1, 3),
    ("Overall NTFS/C→ReFS/D", 0, 3),
)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def arch_name(value):
    return {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(
        value.lower(), value.lower()
    )


def strict_object(items):
    obj = {}
    for k, v in items:
        if k in obj:
            raise ValueError(f"duplicate JSON key {k!r}")
        obj[k] = v
    return obj


@dataclass
class Job:
    source: str
    runner: str
    arch: str
    hardware: str
    host: str
    block: str
    projects: dict = field(default_factory=dict)
    attempted: set = field(default_factory=set)

    @property
    def stratum(self):
        return (self.arch, self.runner, self.hardware)


def parse_job(obj, source, issue, seen_projects):
    if type(obj.get("schema")) is not int or obj["schema"] != 1:
        raise ValueError("unsupported schema")
    for key in ("runner", "arch", "host"):
        if not text(obj.get(key)):
            raise ValueError(f"missing/invalid {key}")
    hw = obj.get("hardware")
    if not (text(hw) or (isinstance(hw, dict) and hw)):
        raise ValueError("missing/invalid hardware")
    hardware = hw if isinstance(hw, str) else json.dumps(hw, sort_keys=True, ensure_ascii=False, allow_nan=False)
    if not (text(obj.get("block")) or type(obj.get("block")) is int):
        raise ValueError("missing/invalid block")
    if not isinstance(obj.get("records"), list):
        raise ValueError("missing/invalid records")
    job = Job(source, obj["runner"], arch_name(obj["arch"]), hardware, obj["host"], str(obj["block"]))
    grouped = defaultdict(dict)
    rejected = set()
    for index, row in enumerate(obj["records"], 1):
        if not isinstance(row, dict) or not text(row.get("id")):
            issue(source, f"record {index}: missing project ID")
            continue
        pid = row["id"]
        job.attempted.add(pid)
        if any(f in row and row[f] != obj[f] for f in ("runner", "arch", "host", "block", "hardware")):
            rejected.add(pid)
            issue(source, f"{pid}: record-level identity disagrees with job")
            continue
        if not text(row.get("cohort")):
            rejected.add(pid)
            issue(source, f"{pid}: missing cohort")
            continue
        cohort = row["cohort"]
        seen_projects[pid].add(cohort)
        key = (cohort, pid)
        mode = (row.get("fs"), row.get("temp"))
        seconds = row.get("seconds")
        if mode not in MODES:
            reason = f"invalid mode {mode}"
        elif mode in grouped[key]:
            reason = f"duplicate {mode}"
        elif row.get("status") != "ok":
            reason = f"{mode}: status {row.get('status')!r}; {row.get('error', '')}"
        elif type(seconds) not in (int, float) or not 0 < seconds < sys.float_info.max or not math.isfinite(seconds):
            reason = f"{mode}: invalid elapsed seconds"
        else:
            grouped[key][mode] = seconds
            continue
        rejected.add(pid)
        issue(source, f"{pid}: {reason}")
    for key, times in grouped.items():
        if key[1] in rejected:
            continue
        missing = [MODE_NAMES[i] for i, mode in enumerate(MODES) if mode not in times]
        if missing:
            issue(source, f"{key[1]}: missing {', '.join(missing)}")
        else:
            job.projects[key] = [times[m] for m in MODES]
    if not job.projects:
        issue(source, "no complete four-condition projects")
    return job


class Report:
    def __init__(self):
        self.content = []

    def heading(self, text):
        self.content.append(("h", text))

    def paragraph(self, text):
        self.content.append(("p", text))

    def table(self, headers, rows):
        self.content.append(("t", [headers] + [list(row) for row in rows]))

    def write(self, out):
        w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        ET.register_namespace("w", w)

        def element(parent, tag, **attrs):
            return ET.SubElement(parent, f"{{{w}}}{tag}", {f"{{{w}}}{k}": str(v) for k, v in attrs.items()})

        def para(parent, value, bold=False, size=20):
            p = element(parent, "p")
            run = element(p, "r")
            style = element(run, "rPr")
            if bold:
                element(style, "b")
            element(style, "sz", val=size)
            element(run, "t").text = re.sub(r"[^\x09\x0A\x0D\x20-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]", "\uFFFD", str(value))

        document = ET.Element(f"{{{w}}}document")
        body = element(document, "body")
        md = []
        for kind, value in self.content:
            if kind != "t":
                para(body, value, kind == "h", 28 if kind == "h" else 20)
                md.extend([("## " if kind == "h" else "") + value, ""])
                continue
            table = element(body, "tbl")
            pr = element(table, "tblPr")
            element(pr, "tblW", w="5000", type="pct")
            borders = element(pr, "tblBorders")
            for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
                element(borders, side, val="single", sz="4", color="B5C2CF")
            grid = element(table, "tblGrid")
            for _ in value[0]:
                element(grid, "gridCol", w=13800 // len(value[0]))
            for i, row in enumerate(value):
                tr = element(table, "tr")
                if i == 0:
                    element(element(tr, "trPr"), "tblHeader")
                for v in row:
                    cell = element(tr, "tc")
                    para(cell, v, i == 0, 17)
                md.append("| " + " | ".join(str(x).replace("|", "\\|").replace("\n", " ") for x in row) + " |")
                if i == 0:
                    md.append("|" + "---|" * len(row))
            md.append("")
        section = element(body, "sectPr")
        element(section, "pgSz", w="15840", h="12240", orient="landscape")
        element(section, "pgMar", top="720", right="900", bottom="720", left="900")
        (out / "report.md").write_text("\n".join(md), encoding="utf-8")
        with zipfile.ZipFile(out / "report.docx", "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
            z.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
            z.writestr("word/document.xml", ET.tostring(document, encoding="utf-8", xml_declaration=True))


def average(vectors):
    return [statistics.mean(col) for col in zip(*vectors)]


def total(vectors):
    return [math.fsum(col) for col in zip(*vectors)]


def num(n):
    return f"{n:.3f}"


def percentage(a, b):
    return (a - b) / a * 100


def generate(args):
    input_dir = args.input.resolve()
    out = args.output.resolve()
    if not input_dir.is_dir():
        raise ValueError("input directory does not exist")
    issues = []
    def issue(src, msg):
        issues.append((str(src), msg))

    manifests = {}
    manifest_families = set()
    coverage = {}
    jobs = []
    observed = defaultdict(set)
    ignored = 0
    files = set(input_dir.rglob("*.json"))
    for family in ("node", "other"):
        for name in ("manifest.json", "coverage.json"):
            candidate = ROOT / family / name
            if candidate.exists() and not any(p.name == name and p.parent.name == family for p in files):
                files.add(candidate)
    for path in sorted(files):
        src = str(path.relative_to(input_dir)) if path.is_relative_to(input_dir) else str(path.relative_to(ROOT))
        try:
            obj = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=strict_object)
            if path.name == "manifest.json" and isinstance(obj, list):
                if obj:
                    manifest_families.add(path.parent.name)
                for row in obj:
                    if not isinstance(row, dict) or not all(text(row.get(f)) for f in ("id", "cohort")):
                        raise ValueError("invalid intended project entry")
                    key = (row["cohort"], row["id"])
                    if key in manifests and manifests[key] != row:
                        raise ValueError(f"conflicting manifest for {key}")
                    manifests[key] = row
            elif path.name == "coverage.json" and isinstance(obj, dict):
                coverage[src] = obj
            elif isinstance(obj, dict) and (path.name == "observations.json" or "records" in obj or {"schema","runner","block"} <= obj.keys()):
                jobs.append(parse_job(obj, src, issue, observed))
            elif path.name == "observations.json":
                raise ValueError("observations.json must contain a job object")
            else:
                ignored += 1
        except (OSError, UnicodeError, ValueError, RecursionError) as ex:
            issue(src, str(ex))
    for c, p in manifests:
        observed[p].add(c)
    bad_ids = {p for p, cohorts in observed.items() if len(cohorts) > 1}
    for p in sorted(bad_ids):
        issue(p, "conflicting cohort labels: " + ", ".join(sorted(observed[p])))
    host_count = Counter(job.host for job in jobs)
    repeats = Counter((j.arch, j.runner, j.block, pid) for j in jobs for pid in j.attempted)
    groups = defaultdict(list)
    for job in jobs:
        if host_count[job.host] != 1:
            issue(job.source, "duplicate VM job identity; cannot establish independent jobs")
            continue
        if job.runner in EXPECTED.values() and EXPECTED.get(job.arch) != job.runner:
            issue(job.source, "runner/architecture mismatch; job rejected")
            continue
        job.projects = {k: v for k, v in job.projects.items() if k[1] not in bad_ids}
        for key in list(job.projects):
            if repeats[job.arch, job.runner, job.block, key[1]] > 1:
                del job.projects[key]
                issue(job.source, f"{key[1]}: duplicate project repeat within runner/arch")
        groups[job.stratum].append(job)

    expected_arch = set(EXPECTED)
    arches = sorted({s[0] for s in groups})
    for a in sorted(expected_arch - set(arches)):
        issue(a, "no usable VM job for expected architecture")
    for a, runner, _ in sorted(groups):
        if EXPECTED.get(a) != runner:
            issue(runner, f"unplanned runner for {a}; exploratory data only")
    for family in sorted({"node", "other"} - manifest_families):
        issue("coverage", f"missing or empty {family}/manifest.json")
    planned = set(manifests)
    universe = {(c, p) for p, cohorts in observed.items() for c in cohorts}
    scope = planned or universe
    if planned:
        for key in sorted(universe - planned):
            issue("/".join(key), "not in supplied manifests; descriptive only")
    common = {}
    means = {}
    kinds = {}
    for src, inventory in coverage.items():
        for item in inventory.get("targets", []) if isinstance(inventory.get("targets"), list) else []:
            if isinstance(item, dict) and text(item.get("id")) and text(item.get("kind")):
                kinds[item["id"]] = item["kind"]
                if planned and item["id"] not in {pid for _, pid in planned}:
                    issue(src, f"included target {item['id']} absent from manifests")
    node_plan = {k for k in planned if k[0] == "node"}
    other_plan = planned - node_plan
    counts = Counter(kinds.get(pid, "unclassified") for _, pid in node_plan)
    if (len(node_plan), counts["checkout-build"], counts["build-substep"]) != (149, 5, 3) or counts["unclassified"]:
        issue("coverage", "full Node campaign requires 149 classified operations including five strict checkout builds and three build substeps")
    if len(other_plan) != 6:
        issue("coverage", "full cross-language campaign requires six non-Node build adapters")
    for s, blocks in sorted(groups.items()):
        means[s] = {}
        for key in sorted(universe):
            present = [j.projects[key] for j in blocks if key in j.projects]
            if present:
                means[s][key] = average(present)
    design_labels = {str(i) for i in range(args.expected_blocks)}
    for a in arches:
        common[a] = set()
        arch_jobs = [j for s in groups if s[0] == a and s[1] == EXPECTED.get(a) for j in groups[s]]
        for k in sorted(scope):
            attempted = [j for j in arch_jobs if k[1] in j.attempted]
            successful = [j for j in attempted if k in j.projects]
            labels = {j.block for j in successful if EXPECTED.get(a) == j.runner}
            if labels != design_labels:
                issue(f"{a}/{k[1]}", f"planned block labels 0…{args.expected_blocks-1}; usable on expected runner: {', '.join(sorted(labels)) or 'none'}")
            if successful and len(attempted) == len(successful):
                common[a].add(k)
    combined_keys = scope.intersection(*(common[a] for a in expected_arch)) if expected_arch <= set(arches) else set()
    if not planned:
        issue("coverage", "no intended project manifest; only observed projects can be assessed")
    complete = bool(planned and combined_keys == planned and not issues and jobs)
    status = "FINAL" if complete else ("PRELIMINARY — partial" if any(means.values()) else "PRELIMINARY — no usable timings")
    r = Report()
    r.heading("Windows runner storage study | " + status)
    r.paragraph("Decision metric: elapsed time to run one pass of each common measured project, not the average of project percentages. Positive savings mean faster; negative savings mean slower.")
    r.paragraph(f"Expected architectures: {', '.join(sorted(expected_arch))}. Recognized job artifacts: {len(jobs)}. Accepted repeat jobs: {sum(map(len, groups.values()))}. Hardware strata: {len(groups)}. Manifests: {len(planned)} intended projects. Non-timing JSON ignored: {ignored}.")
    r.paragraph("Each comparison requires all four successful, unique conditions for the same project in the same VM job. C/D denotes TEMP location, not the base workspace filesystem. The protocol requires equivalent storage on the same physical data disk; these labels and times alone cannot verify disk identity, condition order, cache state, or VM independence.")
    r.heading("Coverage of the planned comparisons")
    coverage_sets = [
        ("Node only: all mixed operations", node_plan, 149),
        ("Node only: strict checkout builds", {k for k in node_plan if kinds.get(k[1]) == "checkout-build"}, 5),
        ("Node only: build substeps", {k for k in node_plan if kinds.get(k[1]) == "build-substep"}, 3),
        ("Other technologies only", other_plan, 6),
    ]
    r.table(["Scope", "Campaign target", "In manifests", "Usable x64", "Usable arm64", "Common to both"],
            [[name, target, len(keys), len(keys & common.get("x64", set())), len(keys & common.get("arm64", set())), len(keys & combined_keys)]
             for name, keys, target in coverage_sets])
    r.heading("Workload totals and paired effects")
    r.paragraph("The all-project pass describes one pass of the exact mixed benchmark suite, not a build-only speedup. Node package proxies, API checks, unit tests and runtime self-tests are not application builds. Build substeps are not complete builds. Separate rows show each catalog kind and, when identifiable, the Node checkout builds plus the cross-language build adapters without Node substeps or non-build operations.")
    r.paragraph("A Node pass counts one representative operation per target: median whole-process elapsed seconds after one excluded warm-up, from three launches for checkout build definitions (including the Fluent substep) and five for other operations. Preparation, install and wrapper validation are excluded. The other technology adapters time one build invocation after preparation. These are different timing boundaries: the mixed total is a workload index, not observed CI job duration. Inner launches are not independent VM repeats.")
    r.paragraph(f"Planned blocks: {args.expected_blocks} (zero-based). Jobs may shard a repeat across disjoint projects. For each architecture, a project must have at least one matched quartet and no incomplete attempted job. A wholly missing repeat permits preliminary estimates only. For each project average repeats within its runner/hardware stratum, then weight its represented strata equally. Sum these project means for one pass. Combined totals sum one such pass per expected architecture, restricted to shared projects; no fleet-share weighting. Percentages use the contrast's baseline. Cohorts are not interchangeable repetitions.")
    r.paragraph("A Windows toolchain may be missing, native, or emulated depending on the image and architecture. Runtimes, compilers, native module support, dependency availability, and task sizes differ across projects. Compare filesystem modes within the same toolchain and VM; do not interpret elapsed-time differences between languages or architectures as filesystem effects. A partial suite may favor portable projects: omitted builds are unknown, not zero-duration.")
    summary = []
    effects = []
    def add_total(label, keys, vector):
        summary.append([label, len(keys), *[f"{num(v)} / {num(v / 60)}" for v in vector]])
        for effect, start, end in EFFECTS:
            a, b = vector[start], vector[end]
            effects.append([label, effect, num(a), num(b), num(a-b), num((a-b)/60), f"{percentage(a,b):+.2f}%", f"{(a-b)/60*SENSITIVITY_USD_PER_MINUTE:.5f}"])

    def arch_vector(a, keys):
        return total([average([means[s][k] for s in sorted(groups) if s[0] == a and s[1] == EXPECTED.get(a) and k in means[s]]) for k in sorted(keys)])

    for label, keys in [(a, common[a]) for a in arches] + [("Combined", combined_keys)]:
        if not keys:
            continue
        splits = [("all projects", keys)]
        for name, subset in (("Node only: all mixed operations", {k for k in keys if k[0] == "node"}),
                             ("Other technologies only", {k for k in keys if k[0] != "node"})):
            if subset:
                splits.append((name, subset))
        splits += [(c, {k for k in keys if k[0] == c}) for c in sorted({k[0] for k in keys} - {"node"})]
        build_only = {k for k in keys if k[0] != "node" or kinds.get(k[1]) == "checkout-build"}
        if kinds and build_only and build_only != keys:
            splits.append(("checkout + cross-language builds only", build_only))
        node_labels = {"checkout-build":"Node only: strict checkout builds", "build-substep":"Node only: build substeps"}
        splits += [(node_labels.get(kind, f"{c}: {kind}"), {k for k in keys if k[0] == c and kinds.get(k[1]) == kind})
                   for c, kind in sorted({(k[0], kinds[k[1]]) for k in keys if k[1] in kinds})]
        for cohort, subset in splits:
            vec = total([arch_vector(a, subset) for a in sorted(expected_arch)]) if label == "Combined" else arch_vector(label, subset)
            add_total(f"{label} | {cohort}", subset, vec)
    if summary:
        scope_label = "Combined | all projects"
        head = [row for row in effects if row[0] == scope_label][:3]
        if head:
            r.heading("Decision for the measured portfolio")
            r.paragraph("One pass on x64 plus one on Arm64, equal architecture weight by pass count. Positive means time saved. This is not a forecast of the fleet's workload mix or actual GitHub infrastructure costs.")
            r.table(["Change", "Minutes saved", "Time saved", "USD at assumed $0.01/min"], [[row[1], row[5], row[6], row[7]] for row in head])
            r.paragraph("Public standard runner customer charge: $0. Actual GitHub dollar savings = minutes saved times GitHub's internal marginal cost per runner-minute; that rate is not public.")
        r.table(["Pass | scope", "# projects", *[n + " s / min" for n in MODE_NAMES]], summary)
        r.table(["Scope", "Contrast", "Before s", "After s", "Saved s", "Saved min", "Saved %", "Assumed USD saved*"], effects)
    else:
        r.paragraph("No matched portfolio estimate is available. Missing timings are not zeros.")
    r.heading("Repeat variability and hardware")
    r.paragraph("A block can span multiple VM shards. Each stratum compares only its fixed intersection of projects across represented block labels. Sums are elapsed project times, not parallel wall-clock time. Spreads are observed min–max paired overall savings, not confidence intervals. Small samples and unknown fleet mixture limit generalization; there is no inferential estimate from a single block.")
    strata_ids = {s: f"S{i}" for i, s in enumerate(sorted(groups), 1)}
    for s, sid in strata_ids.items():
        jobs_by_block = defaultdict(list)
        for j in groups[s]:
            jobs_by_block[j.block].append(j)
        datasets = {b: {k: v for j in js for k, v in j.projects.items()} for b, js in jobs_by_block.items()}
        keys = common[s[0]].intersection(*(set(d) for d in datasets.values()))
        r.paragraph(f"{sid}: {s[0]} | {s[1]} | hardware: {s[2]} | n={len(datasets)} repeat block(s) on {len(groups[s])} VM jobs | common projects: {len(keys)}")
        rows, saves = [], []
        for b, d in sorted(datasets.items()):
            v = total([d[k] for k in sorted(keys)]) if keys else None
            delta = v[0] - v[3] if v else None
            rows.append([b, ", ".join(sorted(j.host for j in jobs_by_block[b])), *([num(t) for t in v] if v else ["—"]*4), num(delta) if v else "—"])
            if v:
                saves.append(delta)
        r.table(["Block", "VM job", *MODE_NAMES, "Overall saved s"], rows)
        if len(saves) > 1:
            r.paragraph(f"Overall paired savings range {num(min(saves))} to {num(max(saves))} s; sample SD {num(statistics.stdev(saves))} s.")
    r.heading("Per-project timings (seconds)")
    r.paragraph("Each row averages only matched quartets within its hardware stratum. Descriptive rows missing from the architecture’s common portfolio do not contribute to headline totals.")
    projects = []
    for s, sid in strata_ids.items():
        for k, v in sorted(means[s].items()):
            n = sum(k in j.projects for j in groups[s])
            projects.append([sid, *k, n, "yes" if k in common[s[0]] and s[1] == EXPECTED.get(s[0]) else "no", *[num(t) for t in v], num(v[0]-v[3]), f"{percentage(v[0],v[3]):+.2f}%"])
    project_headers = ["Stratum", "Cohort", "Project", "Blocks", "In arch total", *MODE_NAMES, "Saved s", "Saved %"]
    if projects:
        r.table(project_headers, projects)
    else:
        r.paragraph("No complete project quartet.")
    r.heading("Runner cost")
    r.paragraph(f"Public repositories, standard GitHub-hosted runners: $0 user charge for runner minutes; user billing savings $0. Actual GitHub internal cost and realized dollar savings cannot be measured from these timings. *Assumed USD saved is sensitivity only: saved workload-minutes × ${SENSITIVITY_USD_PER_MINUTE:.2f} per runner-minute. This fixed illustrative rate for both architectures is neither a published billing rate nor an estimate of GitHub's rate. A negative result means additional assumed cost. Elapsed workload time excludes other job overhead and is not an invoice.")
    r.heading("Intended projects and exclusions")
    if planned:
        r.table(["Cohort", "Intended project", "In common portfolio by architecture"], [[c, p, ", ".join(a for a in arches if (c,p) in common[a]) or "none"] for c,p in sorted(planned)])
    else:
        r.paragraph("No intended-project manifest available.")
    for src, obj in coverage.items():
        render_coverage(r, src, obj)
    if not coverage:
        r.paragraph("No separate inclusion/exclusion coverage inventory available.")
    r.heading("Omissions and validity checks")
    if issues:
        r.table(["Artifact or scope", "Reason"], issues)
    else:
        r.paragraph("No detected omissions within the declared scope.")
    out.mkdir(parents=True, exist_ok=True)
    r.write(out)
    for filename, headers, rows in (("projects.csv", project_headers, projects), ("effects.csv", ["Scope","Contrast","Before seconds","After seconds","Saved seconds","Saved minutes","Saved percent","Sensitivity USD saved at 0.01/min"], effects), ("omissions.csv", ["Artifact or scope","Reason"], issues), ("strata.csv", ["Stratum","Architecture","Runner","Hardware"], [[sid,*s] for s,sid in strata_ids.items()])):
        with (out / filename).open("w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerows([headers, *rows])
    print(f"{status}: {out / 'report.docx'}")
    return 2 if args.final and not complete else 0


def render_coverage(r, src, obj):
    r.paragraph(f"Coverage inventory: {src}")
    for key, value in obj.items():
        if key == "targets" and isinstance(value, list) and all(isinstance(item, dict) for item in value):
            r.table(["Target", "Operation", "Kind", "Included ID", "Exclusion reason"],
                    [[display(row.get(k)) for k in ("target", "operation", "kind", "id", "reason")] for row in value])
        elif isinstance(value, dict):
            r.table([key, "Detail"], [[k, display(v)] for k, v in value.items()])
        elif isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
            fields = list(dict.fromkeys(k for row in value for k in row))
            if fields:
                r.table(fields, [[display(row.get(k)) for k in fields] for row in value])
        else:
            r.paragraph(f"{key}: {display(value)}")


def display(value):
    if value is None:
        return "—"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expected-blocks", type=int, default=os.environ.get("EXPECTED_BLOCKS", "4"), help="planned repeat labels per runner/project (default: EXPECTED_BLOCKS or 4)")
    parser.add_argument("--final", action="store_true", help="exit 2 if full campaign coverage was not verified; still writes preliminary report")
    args = parser.parse_args()
    if args.expected_blocks is not None and args.expected_blocks < 1:
        parser.error("--expected-blocks must be positive")
    try:
        return generate(args)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
