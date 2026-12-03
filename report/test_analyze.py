import csv
import json
import os
import shutil
import subprocess
import sys
import unittest
import uuid
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile


HERE = Path(__file__).resolve().parent
MODES = [("NTFS", "C", 1), ("NTFS", "D", .8), ("ReFS", "C", .75), ("ReFS", "D", .5)]


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.root = HERE / (".fixture-" + uuid.uuid4().hex)
        self.addCleanup(shutil.rmtree, self.root)
        self.input = self.root / "downloaded"
        self.out = self.root / "results"
        for cohort, pid in (("node", "n"), ("other", "p")):
            self.write(f"{cohort}/manifest.json", [{"cohort":cohort, "id":pid}])
        self.write("node/coverage.json", {"targets":[{"operation":"skip-test","id":None,"reason":"not a build"}]})
        self.write("meta.json", {"workflow":"not a sample"})

    def write(self, name, data):
        path = self.input.joinpath(*name.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def job(self, arch, block, cohort, pid, baseline, hw):
        host = f"{arch}-{block}-{pid}"
        return dict(schema=1, runner="windows-2025" if arch == "X64" else "windows-11-arm", arch=arch, block=block, hardware=hw, host=host, records=[
            dict(cohort=cohort, id=pid, fs=fs, temp=temp, seconds=baseline*m, status="ok") for fs,temp,m in MODES
        ])

    def execute(self, *args, expected=0):
        cmd = [sys.executable, "-B", str(HERE / "analyze.py"), "--input", str(self.input), "--output", str(self.out), *args]
        run = subprocess.run(cmd, capture_output=True, env={**os.environ,"EXPECTED_BLOCKS":"3","PYTHONIOENCODING":"utf-8"})
        self.assertEqual(run.returncode, expected, run.stderr.decode())
        with ZipFile(self.out / "report.docx") as archive:
            self.assertIsNone(archive.testzip())
            for name in archive.namelist():
                ElementTree.fromstring(archive.read(name))
            self.assertIn(b"Runner cost", archive.read("word/document.xml"))
        return (self.out / "report.md").read_text(encoding="utf-8")

    def read_rows(self, name):
        with (self.out / name).open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def test_matched_shards_variants_and_architecture_weighting(self):
        for arch in ("X64", "ARM64"):
            for b in range(3):
                for cohort,pid in (("node","n"),("other","p")):
                    n = 50 if pid == "p" else (200 if arch == "ARM64" else [100, 110, 140][b])
                    j = self.job(arch, b, cohort, pid, n, "B" if arch == "X64" and b == 2 and pid == "n" else "A")
                    self.write(j["host"]+"/observations.json", j)
        report = self.execute("--final", expected=2)
        self.assertIn("PRELIMINARY", report)
        self.assertIn("not a build", report)
        effects = {(r["Scope"],r["Contrast"]):r for r in self.read_rows("effects.csv")}
        combined = effects["Combined | all projects","Overall NTFS/C→ReFS/D"]
        self.assertEqual(float(combined["Before seconds"]), 422.5)
        self.assertEqual(float(combined["Saved seconds"]), 211.25)
        self.assertEqual(combined["Saved percent"], "+50.00%")
        self.assertAlmostEqual(float(combined["Sensitivity USD saved at 0.01/min"]), 211.25/60*.01, places=5)
        self.assertEqual(float(effects["Combined | Node only: all mixed operations","Overall NTFS/C→ReFS/D"]["Before seconds"]), 322.5)
        hardware = {r["Stratum"]:r["Hardware"] for r in self.read_rows("strata.csv") if r["Architecture"] == "x64"}
        self.assertEqual({hardware[r["Stratum"]]:float(r["NTFS/C"]) for r in self.read_rows("projects.csv") if r["Stratum"] in hardware and r["Project"] == "n"}, {"A":105,"B":140})
        for effect, expected in (("Base FS (TEMP C)",12.5),("TEMP C→D on NTFS",10),("TEMP C→D on ReFS",12.5)):
            self.assertEqual(float(effects["x64 | other",effect]["Saved seconds"]), expected)

    def test_full_mixed_campaign_then_missing_arm_shard(self):
        node = [{"id":f"n{i}", "cohort":"node"} for i in range(149)]
        other = [{"id":f"o{i}", "cohort":cohort} for i,cohort in enumerate(("cpp","dotnet","java","python","rust","go"))]
        self.write("node/manifest.json", node)
        self.write("other/manifest.json", other)
        self.write("node/coverage.json", {"targets":[
            {**p, "kind":"checkout-build" if i < 5 else ("build-substep" if i < 8 else "package-proxy")}
            for i, p in enumerate(node)]})
        for arch in ("X64", "ARM64"):
            for shard, entries in (("slow",node[:1]),("rest",node[1:]+other)):
                job = self.job(arch, 0, "node","stub", 1,"hardware")
                job.update(host=f"{arch}-{shard}", records=[])
                for p in entries:
                    baseline = 200 if p["id"] == "n0" else 10
                    rows = self.job(arch, 0, p["cohort"],p["id"],baseline,"hardware")["records"]
                    if p["id"] == "n0":
                        rows[-1]["seconds"] = 200
                    job["records"].extend(rows)
                self.write(f"{arch}-{shard}.json", job)
        self.assertIn(" | FINAL", self.execute("--expected-blocks","1","--final"))
        results = {r["Scope"]:r for r in self.read_rows("effects.csv") if r["Contrast"] == "Overall NTFS/C→ReFS/D"}
        self.assertEqual(results["x64 | Node only: all mixed operations"]["Saved percent"], f"{740 / 1680 * 100:+.2f}%")
        self.assertEqual(results["x64 | Node only: strict checkout builds"]["Before seconds"], "240.000")
        self.assertEqual(results["x64 | Node only: build substeps"]["Before seconds"], "30.000")
        self.assertEqual(results["x64 | Other technologies only"]["Before seconds"], "60.000")
        (self.input / "ARM64-slow.json").unlink()
        report = self.execute("--expected-blocks","1","--final", expected=2)
        self.assertIn("PRELIMINARY", report)
        self.assertIn("arm64/n0", report)
        results = {r["Scope"]:r for r in self.read_rows("effects.csv") if r["Contrast"] == "Overall NTFS/C→ReFS/D"}
        self.assertEqual(results["Combined | Node only: strict checkout builds"]["Before seconds"], "80.000")

    def test_missing_and_invalid_jobs_not_pooled(self):
        j = self.job("X64", 0, "node","n", 10,"h")
        self.write("partial.json", {**j, "records":j["records"][:-1]})
        self.write("split.json", {**j, "host":"other", "records":j["records"][-1:]})
        j = self.job("X64", 0, "other","p", 8,"h")
        self.write("ok.json", j)
        j = self.job("X64", 1, "other","p", 12,"h")
        j["records"][0]["seconds"] = float("nan")
        self.write("bad.json", j)
        report = self.execute("--final", expected=2)
        self.assertIn("PRELIMINARY", report)
        self.assertIn("No matched portfolio estimate", report)
        self.assertIn("invalid elapsed seconds", report)
        rows = self.read_rows("projects.csv")
        self.assertEqual([(r["Project"],r["In arch total"]) for r in rows], [("p","no")])

    def test_empty_and_mismatched_labels(self):
        report = self.execute()
        self.assertIn("no usable timings", report)
        self.assertIn("$0 user charge", report)
        j = self.job("X64", 0, "node","n", 5,"A")
        self.write("mismatch.json", {**j, "runner":"windows-11-arm"})
        self.assertIn("runner/architecture mismatch", self.execute())


if __name__ == "__main__":
    unittest.main()
