$ErrorActionPreference = 'Stop'
$repo = (Get-Location).Path
$manifest = @(Get-Content -Raw "$env:SUITE\manifest.json" | ConvertFrom-Json)
$inventory = Get-Content -Raw evidence\inventory.json | ConvertFrom-Json
$rows = [Collections.Generic.List[object]]::new()
$result = [ordered]@{
    schema = 1; runner = $env:LABEL; arch = $env:RUNNER_ARCH
    hardware = "$($inventory.cpu)|$($inventory.cores)|$($inventory.memoryGiB)|$($inventory.diskBus)|$($inventory.diskModel)|$($inventory.diskBytes)|$($inventory.image)"
    host = "$env:GITHUB_RUN_ID-$env:GITHUB_RUN_ATTEMPT-$env:SUITE-$env:LABEL-$env:BLOCK-$env:SHARD-$env:COMPUTERNAME"
    block = [int]$env:BLOCK; records = $rows
}
$file = Join-Path $repo 'evidence\observations.json'
$orders = @(@(0,1,3,2),@(1,2,0,3),@(2,3,1,0),@(3,0,2,1))
$originalTemp = $env:TEMP
$originalTmp = $env:TMP
$cache = 'C:\matched-storage-cache'
$ctemp = 'C:\matched-storage-temp'
function Remove-CellDirectory([string]$path) {
    if ($path -notin @('R:\study\work','S:\study\work',
            'R:\study\tmp','S:\study\tmp',
            'C:\matched-storage-cache\cell','C:\matched-storage-temp\cell')) {
        throw "Unexpected cleanup path: $path"
    }
    if (Test-Path -LiteralPath $path) {
        $item = Get-Item -LiteralPath $path -Force
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Unexpected directory link: $path" }
        Remove-Item -LiteralPath $item.FullName -Recurse -Force -ErrorAction Stop
    }
}
foreach ($id in $env:IDS.Split(',')) {
    $item = @($manifest | Where-Object id -ceq $id)
    if ($item.Count -ne 1) { throw "Manifest mismatch: $id" }
    $hash = [Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($id))
    $order = $orders[($hash[0] + [int]$env:BLOCK) % 4]
    foreach ($cell in $order) {
        $fs = if ($cell -lt 2) { 'NTFS' } else { 'ReFS' }
        $temp = if ($cell % 2 -eq 0) { 'C' } else { 'D' }
        $base = if ($fs -eq 'NTFS') { 'R:\study' } else { 'S:\study' }
        $root = "$base\work"
        $tmp = if ($temp -eq 'C') { "$ctemp\cell" } else { "$base\tmp" }
        $cacheRoot = "$cache\cell"
        $row = [ordered]@{ id=$id; cohort=$item[0].cohort; fs=$fs; temp=$temp; order=$rows.Count; status='failed'; seconds=$null }
        try {
            foreach ($path in @($root,$tmp,$cacheRoot)) {
                if (Test-Path -LiteralPath $path) { throw "Expected fresh directory: $path" }
                New-Item -ItemType Directory -Path $path -Force | Out-Null
            }
            $env:TEMP = $env:TMP = $env:TMPDIR = $tmp
            $env:GOCACHE = "$cacheRoot\go-build"
            $env:GOMODCACHE = "$cacheRoot\go-mod"
            $env:GRADLE_USER_HOME = "$cacheRoot\gradle"
            $env:NUGET_PACKAGES = "$cacheRoot\nuget"
            $env:npm_config_cache = "$cacheRoot\npm"
            $env:CARGO_HOME = "$cacheRoot\cargo"
            $env:PIP_CACHE_DIR = "$cacheRoot\pip"
            $env:DOTNET_CLI_HOME = "$cacheRoot\dotnet"
            $prepare = "$repo\$env:SUITE\prepare.ps1"
            $build = "$repo\$env:SUITE\build.ps1"
            & pwsh -NoLogo -NoProfile -File $prepare -Id $id -Root $root
            if ($LASTEXITCODE) { throw "Prepare failed ($LASTEXITCODE)" }
            $env:STUDY_TIMING_FILE = "$cacheRoot\operation-seconds.txt"
            $timer = [Diagnostics.Stopwatch]::StartNew()
            & pwsh -NoLogo -NoProfile -File $build -Id $id -Root $root
            $exitCode = $LASTEXITCODE
            $timer.Stop()
            if ($exitCode) { throw "Build failed ($exitCode)" }
            $row.adapterSeconds = $timer.Elapsed.TotalSeconds
            $row.seconds = $row.adapterSeconds
            if (Test-Path -LiteralPath $env:STUDY_TIMING_FILE) {
                $row.seconds = [double]::Parse((Get-Content $env:STUDY_TIMING_FILE -Raw).Trim(),[cultureinfo]::InvariantCulture)
                if (![double]::IsFinite($row.seconds) -or $row.seconds -le 0 -or $row.seconds -gt $row.adapterSeconds) {
                    throw 'Invalid operation timer'
                }
            }
            $row.status = 'ok'
        } catch {
            $row.error = $_.Exception.Message
            Write-Warning "$id/$fs/$temp failed: $($row.error)"
        } finally {
            $rows.Add($row)
            $result | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $file
            $env:TEMP = $originalTemp
            $env:TMP = $originalTmp
            foreach ($path in @($root,$tmp,$cacheRoot)) { Remove-CellDirectory $path }
        }
    }
}
if (@($rows | Where-Object status -ne 'ok').Count) { throw 'Some conditions failed. Observations retained.' }
