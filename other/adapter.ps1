#requires -Version 7.2
[CmdletBinding()]
param([ValidateSet('prepare','build')][string]$Phase, [string]$Id, [string]$Root)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$PSNativeCommandUseErrorActionPreference = $false
$buildTimer = [Diagnostics.Stopwatch]::new()
function Run([string]$exe, [string[]]$argv) {
    if ($Phase -eq 'build') { $buildTimer.Start() }
    try { & $exe @argv }
    finally { if ($Phase -eq 'build') { $buildTimer.Stop() } }
    if ($LASTEXITCODE -ne 0) { throw "$exe failed ($LASTEXITCODE): $($argv -join ' ')" }
}
function Tool([string]$name) { (Get-Command $name -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source }
$savedEnv = @{}
function SetVar([string]$name, [string]$value) {
    if (!$savedEnv.ContainsKey($name)) { $savedEnv[$name] = [Environment]::GetEnvironmentVariable($name) }
    [Environment]::SetEnvironmentVariable($name, $value)
}
function Require([bool]$ok, [string]$message) { if (!$ok) { throw $message } }
function DirNew([string]$path) { [void][IO.Directory]::CreateDirectory($path) }
function DefaultVar([string]$name, [string]$fallback) {
    if (![Environment]::GetEnvironmentVariable($name)) { SetVar $name $fallback }
}

$osArch = [Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToLowerInvariant()
Require ($IsWindows -and $osArch -in 'x64','arm64') 'Requires Windows x64 or Arm64'
Require ([IO.Path]::IsPathFullyQualified($Root)) 'Root must be absolute'
$entry = @(Get-Content -LiteralPath "$PSScriptRoot\manifest.json" -Raw | ConvertFrom-Json | Where-Object id -CEQ $Id)
Require ($entry.Count -eq 1) "Unknown workload: $Id"
$rev = $entry[0].revision
$base = Join-Path ([IO.Path]::GetFullPath($Root)) "other-$Id"
$src = "$base\src"
$out = "$base\out"
$prep = $Phase -eq 'prepare'
$machine = if ($osArch -eq 'x64') { 'amd64' } else { 'arm64' }
$triple = if ($osArch -eq 'x64') { 'x86_64-pc-windows-msvc' } else { 'aarch64-pc-windows-msvc' }
$project = '.\Src\Newtonsoft.Json\Newtonsoft.Json.csproj'
$marker = "$base\ready.json"
$tool = @{}

Push-Location
try {
    if ($prep) {
        Require (!(Test-Path -LiteralPath $base)) "Fresh workload directory required: $base"
        DirNew $src
        DirNew $out
    } else {
        $state = Get-Content -LiteralPath $marker -Raw | ConvertFrom-Json -AsHashtable
        Require ($state.revision -ceq $rev -and $state.arch -eq $osArch -and $state.path -eq $base) 'Preparation mismatch'
        # Atomic single use: even a failed partial build cannot become a warm retry.
        [IO.File]::Move($marker, "$base\started.json")
        $tool = $state.tools
    }
    Set-Location -LiteralPath $src
    if ($prep) {
        $git = Tool git.exe
        SetVar GIT_TERMINAL_PROMPT '0'
        SetVar GIT_CONFIG_GLOBAL 'NUL'
        SetVar GIT_CONFIG_NOSYSTEM '1'
        Run $git @('init','--quiet')
        Run $git @('config','core.autocrlf','false')
        Run $git @('remote','add','origin',$entry[0].source)
        Run $git @('-c','credential.helper=','fetch','--quiet','--depth=1','--no-tags','origin',$rev)
        Run $git @('checkout','--quiet','--detach','FETCH_HEAD')
        Require ((Run $git @('rev-parse','HEAD')) -ceq $rev) 'Source revision mismatch'
    }

    switch ($Id) {
        'fmt' {
            if ($prep) {
                $vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
                $vcComponent = if ($osArch -eq 'arm64') { 'ARM64' } else { 'x86.x64' }
                $instance = @(Run $vswhere @('-latest','-products','*','-requires',"Microsoft.VisualStudio.Component.VC.Tools.$vcComponent",'-format','json') | ConvertFrom-Json)
                Require ($instance.Count -eq 1) "Install VS Build Tools with $osArch MSVC"
                $generator = switch (([version]$instance[0].installationVersion).Major) {
                    17 { 'Visual Studio 17 2022' }
                    18 { 'Visual Studio 18 2026' }
                    default { throw 'Unsupported VS generator' }
                }
                $bundled = Join-Path $instance[0].installationPath 'Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe'
                $candidates = @($bundled, "$env:ProgramFiles\CMake\bin\cmake.exe") + @(Get-Command cmake.exe -All -ErrorAction SilentlyContinue | ForEach-Object Source)
                foreach ($candidate in $candidates) {
                    if ($candidate -and (Test-Path -LiteralPath $candidate) -and ((Run $candidate @('--help')) -match [regex]::Escape($generator))) {
                        $tool.cmake = $candidate
                        break
                    }
                }
                Require ($tool.ContainsKey('cmake')) "Install CMake with $generator support"
                Run $tool.cmake @('--version')
                $platform = if ($osArch -eq 'arm64') { 'ARM64' } else { 'x64' }
                Run $tool.cmake @('-S','.','-B',$out,'-G',$generator,'-A',$platform,'-T',"host=$platform","-DCMAKE_GENERATOR_INSTANCE=$($instance[0].installationPath)",'-DBUILD_SHARED_LIBS=OFF','-DFMT_TEST=OFF','-DFMT_DOC=OFF','-DFMT_INSTALL=OFF')
            } else {
                Run $tool.cmake @('--build',$out,'--config','Release','--target','fmt','--parallel','2')
                $artifact = "$out\Release\fmt.lib"
            }
        }
        'json-net' {
            DefaultVar DOTNET_CLI_HOME "$base\dotnet-home"
            DefaultVar NUGET_PACKAGES "$base\packages"
            DefaultVar NUGET_HTTP_CACHE_PATH "$env:DOTNET_CLI_HOME\nuget-http"
            SetVar DOTNET_NOLOGO '1'
            SetVar DOTNET_CLI_TELEMETRY_OPTOUT '1'
            SetVar DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE '1'
            $props = @('-p:LibraryFrameworks=net6.0','-p:NuGetAudit=false','-p:UseSharedCompilation=false')
            if ($prep) {
                $tool.dotnet = Tool dotnet.exe
                SetVar DOTNET_CLI_UI_LANGUAGE 'en-US'
                $info = Run $tool.dotnet @('--info')
                $info | Out-Host
                Require (($info -join "`n") -match "(?m)^\s*Architecture:\s*$osArch\s*$") 'Install native .NET SDK 8 or later'
                Require (([version](Run $tool.dotnet @('--version'))).Major -ge 8) 'Install .NET SDK 8 or later'
                Set-Content -LiteralPath "$base\nuget.config" -Value '<configuration><packageSources><clear/><add key="dotnet-public" value="https://pkgs.dev.azure.com/dnceng/public/_packaging/dotnet-public/nuget/v3/index.json"/></packageSources><fallbackPackageFolders><clear/></fallbackPackageFolders></configuration>'
                Copy-Item -LiteralPath "$PSScriptRoot\json-net.lock.json" -Destination "$base\packages.lock.json"
                Run $tool.dotnet (@('restore',$project,'--configfile',"$base\nuget.config",'--disable-build-servers','--locked-mode','--lock-file-path',"$base\packages.lock.json") + $props)
            } else {
                Run $tool.dotnet (@('build',$project,'--no-restore','--disable-build-servers','-c','Release','-m:2') + $props)
                $artifact = "$src\Src\Newtonsoft.Json\bin\Release\net6.0\Newtonsoft.Json.dll"
            }
        }
        'json-java' {
            if ($prep) {
                $javac = Tool javac.exe
                $info = & $javac '-J-XshowSettings:properties' '-version' 2>&1
                $javaArch = if ($osArch -eq 'arm64') { 'aarch64' } else { 'amd64' }
                Require ($LASTEXITCODE -eq 0 -and ($info -join "`n") -match "(?m)^\s*os\.arch = $javaArch\s*$") 'Install a native JDK'
                $tool.javac = $javac
                $homeLine = @($info | ForEach-Object { "$_" } | Where-Object { $_ -match '^\s*java\.home = ' })[0]
                $tool.jar = (Get-Item -LiteralPath "$( ($homeLine -split ' = ',2)[1] )\bin\jar.exe").FullName
                Run $tool.javac @('-version')
                $sources = Get-ChildItem -LiteralPath '.\src\main\java\org\json' -Filter '*.java' -File | Sort-Object Name
                $sources | ForEach-Object { "src/main/java/org/json/$($_.Name)" } | Set-Content -Encoding utf8NoBOM -LiteralPath "$base\sources.args"
            } else {
                DirNew "$out\classes"
                Run $tool.javac @('--release','8','-encoding','UTF-8','-d',"$out\classes","@$base\sources.args")
                $artifact = "$out\json.jar"
                Run $tool.jar @('--create','--file',$artifact,'-C',"$out\classes",'.')
            }
        }
        'flit-core' {
            if ($prep) {
                $tool.python = Tool python.exe
                $info = Run $tool.python @('-I','-c','import platform,sys; print(platform.machine().lower(), sys.version)')
                $info | Out-Host
                Require ($info -match "^$machine ") 'Install native CPython 3'
            } else {
                Set-Location -LiteralPath "$src\flit_core"
                SetVar SOURCE_DATE_EPOCH '1704067200'
                Run $tool.python @('-E','-S','-B','-m','flit_core.wheel','--outdir',$out)
                $artifact = "$out\flit_core-3.10.1-py3-none-any.whl"
            }
        }
        'ripgrep' {
            DefaultVar CARGO_HOME "$base\cargo-home"
            SetVar CARGO_TARGET_DIR $out
            SetVar CARGO_INCREMENTAL '0'
            SetVar RUSTC_WRAPPER ''
            SetVar RUSTC_WORKSPACE_WRAPPER ''
            if ($prep) {
                $tool.cargo = Tool cargo.exe
                $v = Run $tool.cargo @('-Vv')
                $v | Out-Host
                Require (($v -join "`n") -match "(?m)^host: $triple\s*$") 'Install native MSVC Cargo host'
                $v = Run (Tool rustc.exe) @('-vV')
                $v | Out-Host
                Require (($v -join "`n") -match "(?m)^host: $triple\s*$") 'Install native MSVC rustc host'
                Run $tool.cargo @('fetch','--locked','--target',$triple)
            } else {
                Run $tool.cargo @('build','--frozen','--release','--bin','rg','--target',$triple,'-j','2')
                $artifact = "$out\$triple\release\rg.exe"
            }
        }
        'gofumpt' {
            SetVar GOENV 'off'
            SetVar GOTOOLCHAIN 'local'
            SetVar GOWORK 'off'
            DefaultVar GOMODCACHE "$base\gomod"
            DefaultVar GOPATH "$env:GOMODCACHE-gopath"
            DefaultVar GOCACHE "$base\go-cache"
            SetVar CGO_ENABLED '0'
            SetVar GOOS 'windows'
            SetVar GOARCH $machine
            SetVar GOFLAGS ''
            SetVar GOPRIVATE ''
            SetVar GONOSUMDB ''
            SetVar GONOPROXY ''
            SetVar GOSUMDB 'sum.golang.org'
            if ($prep) {
                SetVar GOPROXY 'https://proxy.golang.org'
                $tool.go = Tool go.exe
                Run $tool.go @('version')
                Require ((Run $tool.go @('env','GOHOSTARCH')) -eq $machine) 'Install native Go'
                Run $tool.go @('mod','vendor')
            } else {
                SetVar GOPROXY 'off'
                $artifact = "$out\gofumpt.exe"
                Run $tool.go @('build','-a','-p','2','-mod=vendor','-trimpath','-buildvcs=false','-o',$artifact,'.')
            }
        }
    }

    if ($prep) {
        @{revision=$rev; arch=$osArch; path=$base; tools=$tool} | ConvertTo-Json | Set-Content -LiteralPath $marker
    } else {
        Require ((Get-Item -LiteralPath $artifact -ErrorAction Stop).Length -gt 0) "Empty artifact: $artifact"
        if ($env:STUDY_TIMING_FILE) {
            $seconds = $buildTimer.Elapsed.TotalSeconds.ToString('F9', [Globalization.CultureInfo]::InvariantCulture)
            [IO.File]::WriteAllText($env:STUDY_TIMING_FILE, $seconds)
        }
        Write-Host "Built $artifact"
    }
} finally {
    Pop-Location
    foreach ($name in $savedEnv.Keys) { [Environment]::SetEnvironmentVariable($name,$savedEnv[$name]) }
}
