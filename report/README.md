# Generate the study report

From the repository root, using Python 3.9+ (standard library only):

```shell
python report/analyze.py --input downloaded --output results
```

`downloaded` must exist; it can be empty. Preserve each VM artifact in its own subdirectory. Output: `report.docx`, `report.md`, `effects.csv`, `projects.csv`, `strata.csv`, `omissions.csv`. Running again replaces those files. The DOCX contains native Word tables, including the per-block results. The standalone CSV tables use `strata.csv` to identify runner and hardware variants.

The analyzer recursively discovers schema-1 timing JSON, ignores unrelated workflow metadata, and loads `node/manifest.json`, `other/manifest.json` and available `coverage.json` inventories from the input or checkout. A downloaded suite manifest takes precedence over its checkout counterpart. Use manifests from the campaign revision, not an unrelated checkout.

`FINAL` requires 149 classified Node operations (including five strict checkout builds and three build substeps), six other build adapters, both expected public runner labels (`windows-2025`/X64 and `windows-11-arm`/ARM64), precisely blocks `0` through `EXPECTED_BLOCKS - 1` for every intended project on both runners, and no validation issues. The default is four blocks; override with the environment variable `EXPECTED_BLOCKS` or `--expected-blocks N`. Disjoint project shards may share a block number; two jobs claiming the same project repeat may not. A changed hardware class does not invalidate a quartet, but starts a separate stratum.

The Node-only total covers the mixed catalog. Strict Node checkout builds, Node build substeps, other Node operation kinds, and the six non-Node technologies are separate rows; these scopes overlap and must not be added together. Each aggregate savings percentage uses the sum of saved seconds divided by the summed baseline. The report distinguishes customer runner charges ($0 for standard public runners) from an illustrative $0.01/minute sensitivity and from unknown actual internal costs.

Partial or empty inputs produce a conspicuously preliminary document. `--final` still writes all outputs but exits with code 2 on incomplete evidence; without it, a preliminary report is a successful output. Missing durations are never replaced with zeros, and individual cells are never matched across VMs. The weighting, restrictions, and denominators are documented in the report.

Run the end-to-end checks using `python -B report/test_analyze.py`. They generate isolated synthetic inputs beneath `report`, inspect the Word package and expected sums and contrasts, and remove their fixtures.
