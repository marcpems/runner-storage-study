# Matched Windows build-storage study

This study asks how much changing the Windows hosted runner **data filesystem** changes build time, independently of moving process temporary files. This is not a benchmark of Microsoft Defender performance mode.

The [campaign](../../actions/workflows/campaign.yml) runs the Node and cross-language suites on public standard `windows-2025` (x64) and `windows-11-arm` (Arm64). [Release assets](../../releases) hold Word reports and raw measurements. Use the coverage and completeness statement in each report before quoting a number.

## What is compared

Each project and repeat runs all four cells **inside one runner job on one VM**. Two equal-size fresh partitions are carved out of the same non-system data disk backing `D:`. Both have 4 KiB allocation units and are mounted below `D:\matched-storage`. One is ordinary NTFS, the other ordinary ReFS, **not** a trusted Dev Drive. The system volume and existing `D:` volume are never reformatted. Allocation order reverses between repeat blocks. OS, CPU, disk, image, installed tools and runner size cannot change between a project's four cells. Hardware differences between jobs are retained, not used as unpaired controls.

| Workspace, inputs, outputs | Process `TEMP`, `TMP`, `TMPDIR` |
|---|---|
| Data disk, NTFS | System disk, C: |
| Data disk, ReFS | System disk, C: |
| Data disk, NTFS | Data disk, same NTFS volume |
| Data disk, ReFS | Data disk, same ReFS volume |

Defender real-time protection is never switched off and Dev Drive scan deferral is not used. If protection is active, the workflow first verifies that the **original** C: temp and D: locations are already excluded. Mounted partitions can fall outside the D: exclusion: in that case the same image policy is mirrored on the two newly created scratch volumes and verified before timing. A failure to establish parity invalidates the run. The workflow does not move `RUNNER_TEMP`, the checkout of the harness, the tool cache, or user profile. The package/build cache environment variables controlled by the harness use fresh C: directories in every cell. Each project adapter documents what it actually builds. Timing covers the build adapter process and its descendants, not queueing, image preparation, source/dependency preparation, or upload. Do not equate this with a guaranteed reduction in a whole billed CI job.

Project-specific counterbalanced order reduces cache/order bias; fresh directories are used per cell. Failed cells and all hardware inventories are retained. The four matched cells eliminate the need to reroll VMs to achieve hardware equivalence **within a comparison**. x64 and Arm64 are separate populations, not matched against one another.

Public standard hosted runners have zero customer charges. GitHub's infrastructure costs are not published; any rate-based dollar equivalent must be distinguished from actual cost. No unmeasured rollout-wide savings should be inferred.
