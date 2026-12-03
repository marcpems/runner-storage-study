# Real artifact staging and the Windows Node metadata cost

## Decision for runner-images #14878

The GitHub Actions runner itself supplies both a real publish and a real release-artifact staging example. ReFS shared over 99% of eligible layout payload in these cases. That saved space and accelerated a second staging copy, but did not make the clean publish or the measured extract-plus-first-stage operation faster. Do not equate byte sharing with critical-path savings or change all Windows runners on this evidence.

## Release workload measurements

Pinned actions/runner v2.338.2 (d1eb12d4b115c301201de27d667284e1a80f2ab5). Four VMs per architecture per experiment. Matched equal-sized 4 KiB NTFS and ordinary ReFS partitions on the same runner data disk. No Defender async mode. x64 real-time scanning off; on Arm64 the harness verified equivalent pre-existing policy replicated on both scratch paths. Results are one mean over four hosts, with within-host medians for repeated phases and balanced filesystem order. Positive saving = shorter elapsed time.

| Timed workload | x64 NTFS to ReFS | x64 saving | Arm64 NTFS to ReFS | Arm64 saving |
|---|---|---:|---|---:|
| Runner.Listener clean Release publish, after restore | 12.623 to 12.916 s | -2.32% | 17.380 to 17.479 s | -0.57% |
| Fresh publish destination, --no-build, same built Listener | 0.886 to 0.906 s | -2.26% | 1.205 to 1.240 s | -2.86% |
| Extract shipped ZIP + stage to first empty layout (replication) | 0.918 to 1.673 s | -82.17% | 1.186 to 1.783 s | -50.27% |
| Stage a second fresh layout from the same extracted source | 0.242 to 0.142 s | +41.51% | 0.396 to 0.182 s | +54.10% |

Publish measured the SDK publish of the self-contained Listener used in the upstream layout, not the entire runner release pipeline. Package cache and output were co-located on each data filesystem. Source acquisition and network restore, warm restaging, artifact validation, archive compression and upload are not included in clean-publish time. Verified the shipped version and identical clean/restaged file hashes per condition. There were 224 publish files: 83,103,744 of 83,587,257 logical bytes shared on x64, 92,270,592 of 92,761,749 on Arm64. First-in-order clean publish lost on all eight VMs irrespective of filesystem; subsecond aggregate differences are not evidence of a universal penalty.

Separately, extracted the official hash-verified Windows release ZIP and called its shipped GitHub.Runner.Sdk.IOUtil.CopyDirectory for bin and externals, as SelfUpdater.CopyLatestRunnerToRoot does. This is the actual copy helper and release payload, not a connected runner update; no download, registration, upload or service restart in the timer. First staged copy slower on all eight replication VMs and all eight original VMs. First-layout shared logical bytes: 257,470,464 / 258,050,795 on x64; 248,119,296 / 248,712,239 on Arm64 (276 files). Second-stage savings were uneven across VMs; they are an isolated repeat-copy benefit, not a saving on the whole release or the first stage.

## What the drive is doing: first copy versus later copies

Freshly write 16 MiB, close, then copy immediately. On ReFS the first automatic copy took 57.45 ms on x64 and 46.70 ms on Arm64. Explicitly flushing the source before close changed the subsequent copy to 0.55 and 0.80 ms. The flush-plus-close itself then took 59.09 and 46.02 ms. Write-through-copy total on ReFS was 62.22 vs 64.22 ms on x64 and 52.07 vs 52.19 ms on Arm64, without vs with preflush. Reference count was 2 in both cases. This isolates a fresh-source persistence cost, not a lack of clone support. These are elapsed-time and extent observations, not a kernel trace identifying a particular internal routine.

As an independent control, explicit buffered streaming without a flush copied the same fresh file on ReFS in 6.20 / 8.20 ms (x64 / Arm64), but produced unshared data (reference count 1). Buffered completion is not a durability guarantee. The previous 16 MiB positive control reused one source after a discarded first copy. Both results are valid, but answer different questions. Adding one byte beyond the 16 MiB cluster boundary did not explain the large first-copy delay. Favor immutable, already materialized inputs reused for several layouts; do not insert flushes just to make the copy timer look better.

## What the tools are doing: metadata, negative lookups and reads

Four public VMs per architecture, seven alternating measured pairs per operation. Same file, process temp, pinned Node v26.13.1 and package set within VM. Timings below are milliseconds for 4,000 calls (npm is one offline process); median of VM medians. Interpret contrasts within an API, not absolute language overhead across Python/ctypes and JS harnesses.

| Operation | x64 NTFS / ReFS | Arm64 NTFS / ReFS |
|---|---:|---:|
| Native GetFileInformationByName, full basic stat, existing | 21.03 / 41.87 | 24.28 / 78.86 |
| Same native API, missing file | 20.94 / 24.97 | 25.80 / 59.03 |
| Native GetFileAttributesW, existing | 15.34 / 13.46 | 29.66 / 28.92 |
| Native GetFileAttributesW, missing | 15.51 / 14.55 | 31.35 / 34.25 |
| Node statSync, existing | 25.19 / 46.13 | 40.30 / 88.41 |
| Node statSync, missing, throwIfNoEntry:false | 21.50 / 27.51 | 37.38 / 60.00 |
| Node existsSync, existing | 36.78 / 54.69 | 59.53 / 103.05 |
| Node existsSync, missing | 17.38 / 16.80 | 36.74 / 38.16 |
| Open, read 4 KiB, close each time | 88.05 / 74.56 | 126.98 / 127.22 |
| Same reads from existing open descriptor | 10.97 / 10.68 | 18.58 / 20.66 |
| npm ls --depth=0 --offline, React package fixture | 337.84 / 341.44 | 597.15 / 587.93 |

The full native stat call reproduces the penalty without Node or npm, including missing files. Ordinary existing files succeeded and missing files returned ERROR_FILE_NOT_FOUND; libuv's documented fast-path code for these results does not require the handle-based retry. The attributes-only alternative largely avoids the penalty, but does not implement full stat semantics. Node's internalModuleStat requests full stat and uses only file/directory/error. Windows existsSync calls access then stat on successful access to handle broken symlinks. A plausible Node/libuv improvement is an attributes-only fast path for ordinary files/directories with a semantics-preserving fallback for reparse points, permissions and ambiguous errors. Profile that change in real module resolution; this experiment did not patch or benchmark a modified Node runtime. Node already has a scoped positive stat cache; do not introduce a global negative cache without mutation/invalidation tests.

For cached reads the picture is different: reopening is much costlier than reusing a handle on both filesystems; no consistent large Arm64 ReFS-specific open/read/close penalty. The small npm list test showed no consistent filesystem disadvantage; it is not npm ci, install, or proof about all npm workloads. Package installation was outside the original survey clock. The previous x64 temp-placement headline was driven by noisy ripgrep startup and did not reproduce; it is not attributable to Node/npm.

## Public evidence and reproduction

Pinned upstream source: https://github.com/actions/runner/tree/d1eb12d4b115c301201de27d667284e1a80f2ab5/src

Listener publish and native/Node/npm paths: https://github.com/marcpems/runner-storage-study/actions/runs/47118316186

First release-stage test: https://github.com/marcpems/runner-storage-study/actions/runs/47119255371

Release staging replication, second copy, file sizes: https://github.com/marcpems/runner-storage-study/actions/runs/47119783051

Flush / no-flush, clone / stream control: https://github.com/marcpems/runner-storage-study/actions/runs/47120309648

Node Windows metadata paths: https://github.com/nodejs/node/blob/v26.13.1/deps/uv/src/win/fs.c and https://github.com/nodejs/node/blob/v26.13.1/src/node_file.cc
