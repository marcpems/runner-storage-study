# Public build workloads

From the experiment root, with an absolute, fresh workload directory:

```powershell
pwsh -NoProfile -File .\other\prepare.ps1 -Id fmt -Root D:\cell
pwsh -NoProfile -File .\other\build.ps1   -Id fmt -Root D:\cell
```

Set `STUDY_TIMING_FILE` to an absolute, new file path to capture tool-only wall seconds (invariant decimal, written only on successful validation). One stopwatch accumulates the duration of native build commands, including both `javac` and `jar` for Java; excludes PowerShell startup, preparation and final artifact verification. Every manifest revision is a Git **commit**, not a tag. Preparation checks it out anonymously, compares `HEAD`, selects tools, and restores/configures without building the benchmark target. Build verifies a nonempty expected artifact and consumes the preparation marker even on failure. Use a new directory and fresh caches per condition, not an incremental rebuild. Nothing deletes an existing checkout.

| ID (release) | Timed work | Native runner prerequisites |
|---|---|---|
| `fmt` (11.1.4) | MSVC Release compilation of `format.cc` and `os.cc` into `fmt.lib`. No tests, docs, or install. | VS 2022/2026 Build Tools with host-native C++ compiler, target libraries and Windows SDK; CMake with selected VS generator (4.2+ for VS 2026). Picks latest suitable VS via `vswhere`; searches bundled, Program Files, then PATH CMake. |
| `json-net` (13.0.3) | Build upstream Json.NET library, Release, only `net6.0`; no restore or compiler/build servers. | Native .NET SDK 8+ on PATH. Restore uses Microsoft's anonymous `dotnet-public` feed and checked-in NuGet dependency lock; no .NET 6 runtime needed. |
| `json-java` (20240303) | Compile the upstream `org.json` production sources with `javac --release 8`; package classes in a JAR. Not the OSGi/Maven distribution. | Native JDK 17/21 (`javac` on PATH); uses the same JDK's `jar`. No Maven plugins or external dependencies. |
| `flit-core` (3.10.1) | Upstream Flit bootstrap build: create the distributable `flit_core-3.10.1-py3-none-any.whl` from its source. | Native CPython 3.11+ (`python` on PATH). Pure-Python packaging, not native extension compilation; no pip, external backend or PyPI access. |
| `ripgrep` (14.1.1) | `cargo build --frozen --release --bin rg` with native MSVC target, including compilation of its locked crate dependencies. | Native MSVC Rust/Cargo (tested 1.86), VS linker and SDK. Prepare needs crates.io. No PCRE2 feature, compiler cache or incremental output. |
| `gofumpt` (v0.7.0) | `go build -a -mod=vendor` compiles the actual CLI, including its Go dependencies and standard library, with cgo off. | Native Go 1.22+ on PATH; no secondary toolchain download. Prepare vendors modules using the public Go proxy/checksum database. |

Use native Windows x64 or Arm64, PowerShell 7.2+, and Git for Windows. Install SDKs before the run, use matching tool versions/settings across compared conditions, and keep PATH and the runner environment unchanged between phases. No credentials or private artifacts are required. If a toolchain, SDK component, package feed or pin is unavailable, record the error as an exclusion/failure, **not** a measurement or an emulated run. JS is intentionally left to the separate Node cohort.

**Storage boundaries.** The checkout, generated native build trees, vendored Go sources, and final products are under `Root\other-<id>`. The adapter never overrides `TEMP`, `TMP`, or `TMPDIR`. It honors harness-supplied `CARGO_HOME`, `DOTNET_CLI_HOME`, `NUGET_PACKAGES`, `GOMODCACHE`, and `GOCACHE`; provide fresh per-cell cache directories on the control volume. Standalone runs fall back to workload-local caches when these variables are absent. `go mod vendor` materializes source inputs in the checkout, but compilation honors the harness's Go cache. `.NET` restore writes normal project assets under `obj`; CMake does toolchain probes during configure. Neither phase is an OS page-cache flush. Builds with worker controls use two jobs. Tiny wheel and Java cells are sensitive to interpreter/JVM startup; compare each workload against itself, not raw times across languages.

**Local smoke validation:** all six artifacts built on Windows Arm64 (VS 2026, .NET 8, JDK 21, CPython 3.11, Rust 1.86, Go 1.24). Checked the Python wheel payload/RECORD, Java class, .NET assembly, and runnable Rust/Go executables. x64 was not exercised locally.
