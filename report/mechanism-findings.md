# Why faster ReFS copies did not make these builds faster

The original campaign measured elapsed workload time, not disk throughput. Two independent follow-ups distinguish operations that really do benefit from ReFS from an apparent x64 temp penalty that did not replicate. Nothing here establishes a fleet-wide saving, an architecture-specific filesystem defect, or a reason to alter Defender settings.

## What we reproduced

On four new public VMs per architecture we alternated NTFS/ReFS order for 12 timed pairs per operation, following one untimed pair. Same physical data disk, ordinary 4 KiB ReFS/NTFS, same native Node executable and existing runner scanning policy. Figures below are medians of the four VM medians per architecture. The synthetic probes exercise the named API; they do not represent the percentage of a build spent in that API.

| Timed operation | x64 NTFS | x64 ReFS | Arm64 NTFS | Arm64 ReFS |
|---|---:|---:|---:|---:|
| Same-volume .NET copy, 16 MiB populated file | 4.922 ms | 0.465 ms | 6.402 ms | 0.546 ms |
| Node `statSync`, existing file, 20,000 calls | 99.0 ms | 192.0 ms | 179.6 ms | 393.5 ms |
| Node `statSync`, missing paths, 20,000 calls | 89.5 ms | 107.8 ms | 172.0 ms | 279.6 ms |
| 2,000 open/read/close cycles on a cached file | 82.3 ms | 76.4 ms | 167.9 ms | 170.8 ms |
| Original React survey operation, including launch | 63.57 ms | 64.68 ms | 131.65 ms | 132.15 ms |

`fsutil file queryExtentsAndRefCounts` on the copied file showed shared extents (reference count 3) on all eight ReFS volumes. Copies really did get faster. But a metadata lookup is not a copy, and a freshly compiled output is not necessarily a clone of an existing file. Dependencies were installed before timing and Node runs were warmed. The larger historical Microsoft advantage is not a general read/write multiplier: its comparison was ordinary copy versus explicit clone on the **same ReFS** volume, with files sized by extents.

## Explaining the portfolio results

**Arm64, temp on C:.** ReFS added 9.369 seconds to the portfolio. Node accounted for 7.889 seconds (84%). Of 155 project estimates, 139 were slower, including 110 slower in all four repeats. The data support a widespread small overhead, not one pathological build. The new metadata and module-loading controls supply a concrete mechanism consistent with that signal. They cannot apportion all 9.369 seconds: the survey did not trace or count metadata calls, clone bytes, or kernel waits per project. The two architecture labels also run different Windows images.

**x64, temp moved on NTFS.** Of the 12.862 added seconds, 12.698 came from ripgrep. Without ripgrep, the other 154 workloads went from 149.104 to 149.268 seconds: only 0.11% slower. One original x64 VM took 302-360 seconds per ripgrep build across all four modes; another with the same reported processor and image took 39-52 seconds. Cargo's own release timings confirm this was build time, not dependency installation. The VM telemetry does not establish why that host was slow.

**Independent ripgrep replication.** Four more public VMs per architecture reran the original pinned build with all conditions and the same counterbalancing. On x64, using the original equal-hardware-stratum estimator, moving temp on NTFS now *saved* 0.39 seconds (originally cost 12.70); switching to ReFS with temp already on the data disk saved only 0.21 seconds (originally 15.21). The first timed build on **every one of the eight new VMs** was the slowest, whichever condition ran first: 9.5-12.8 seconds above the subsequent median on x64, 11.4-18.6 seconds on Arm64. Counterbalancing rotates this cost but cannot guarantee cancellation under unequal host speeds and hardware-stratum weights. No observations were silently discarded. These are separate repeats, not a retroactive replacement for the first campaign.

**Moving temp on ReFS.** Neither side of this comparison changes the workspace filesystem. The ReFS portfolio saved 2.367 seconds on x64 and cost 2.180 seconds on Arm64. The combined 0.187-second saving is cancellation, not proof the two architectures are equivalent. Only process temp moved; the harness's global package/build caches stayed on C:. The study did not measure per-tool temp traffic, and a second mount on the workspace disk is not a second independent device for that workspace.

**Why the x64 numbers add up.** In elapsed seconds, NTFS/C = 241.418, NTFS/D = 254.281, ReFS/C = 243.058 and ReFS/D = 240.692. Start at NTFS/C and finish at ReFS/D: change filesystem first and the net change is +1.640 - 2.367, or about -0.73 seconds. Move temp first and it is +12.862 - 13.589, also about -0.73 seconds. Percentages have different denominators. The 5.34% ReFS win was relative to the elevated NTFS/D cell, not to NTFS/C. Without ripgrep, ReFS/D was **1.08% slower** than NTFS/D on x64.

**Recommendation for #14878:** treat ReFS as a verified optimization for copy-heavy jobs that actually clone substantial same-volume data, not a throughput upgrade for every job or a reason to move all temporary paths. For a rollout case, measure a representative artifact-staging build end to end, including bytes actually cloned and the copy phase's share of the critical path. For a filesystem root-cause claim about Node, trace file operations in representative complete builds; the elapsed-time probes locate a difference but not its internal kernel cause.

## Evidence

- [Original final observations, per-project tables and Word report](https://github.com/marcpems/runner-storage-study/releases/tag/study-47075543119-final)
- [Independent metadata, launch and React probes](https://github.com/marcpems/runner-storage-study/actions/runs/47112089396)
- [Second probe series including populated-file copies and extent evidence](https://github.com/marcpems/runner-storage-study/actions/runs/47112657024)
- [Independent ripgrep repeats](https://github.com/marcpems/runner-storage-study/actions/runs/47112560809)
- [Original unusually slow Cargo job](https://github.com/marcpems/runner-storage-study/actions/runs/47075543119/job/144145792695)
- [Microsoft's December 2022 copy/clone benchmark](https://github.com/microsoft/CopyOnWrite/blob/main/BenchmarkData/Win11_22H2_Dec2022_ReFS.md)
