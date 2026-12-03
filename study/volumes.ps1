$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:STUDY_ENVIRONMENT -ne 'github-hosted' -or
    $env:GITHUB_REPOSITORY -ne 'marcpems/runner-storage-study' -or
    $env:GITHUB_EVENT_NAME -ne 'workflow_dispatch' -or
    $env:LABEL -notin @('windows-2025', 'windows-11-arm') -or
    [string][Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne $env:RUNNER_ARCH) {
    throw 'Only the named disposable public hosted runner workflow may provision volumes.'
}
$evidence = New-Item -ItemType Directory -Path evidence
$os = Get-CimInstance Win32_OperatingSystem
$cpu = @(Get-CimInstance Win32_Processor)
$mp = Get-MpComputerStatus
$pref = Get-MpPreference
$hw = [ordered]@{
    cpu = ($cpu.Name -join ';').Trim(); cores = [Environment]::ProcessorCount
    memoryGiB = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
    image = $env:ImageVersion; imageOS = $env:ImageOS; build = $os.BuildNumber
    realtime = $mp.RealTimeProtectionEnabled; antivirus = $mp.AntivirusEnabled
    exclusions = @($pref.ExclusionPath)
    disks = @(Get-Disk | Select-Object Number,FriendlyName,@{n='Bus';e={[string]$_.BusType}},Size,IsBoot,IsSystem,PartitionStyle)
}
$hw | ConvertTo-Json -Depth 6 | Set-Content "$evidence\inventory.json"
$hw | ConvertTo-Json -Depth 6 | Write-Host
$d = @(Get-Partition -DriveLetter D -ErrorAction SilentlyContinue)
if ($d.Count -ne 1) { throw 'No unambiguous D: data disk; retained inventory, no timings.' }
$d = $d[0]
$disk = Get-Disk -Number $d.DiskNumber
$v = Get-Volume -DriveLetter D
$siblings = @(Get-Partition -DiskNumber $disk.Number | Where-Object PartitionNumber -ne $d.PartitionNumber)
if ($disk.IsBoot -or $disk.IsSystem -or $disk.IsOffline -or $disk.IsReadOnly -or
    $d.IsBoot -or $d.IsSystem -or $disk.PartitionStyle -notin @('GPT','MBR') -or
    $v.FileSystem -ne 'NTFS' -or $v.HealthStatus -ne 'Healthy' -or $v.DriveType -ne 'Fixed' -or
    @($siblings | Where-Object {$_.Type -ne 'Reserved' -or $_.Offset -ge $d.Offset}).Count -or
    (Get-Partition -DriveLetter C).DiskNumber -eq $disk.Number) { throw 'Unexpected D: layout' }
$size = 16GB
$remaining = $d.Size - 2*$size - 32MB
if ($remaining -lt ($d | Get-PartitionSupportedSize).SizeMin -or
    $v.SizeRemaining -lt 2*$size + 16GB) { throw 'Insufficient space to preserve D:' }
$mountRoot = 'D:\matched-storage'
if (Test-Path $mountRoot) { throw "Mount root occupied: $mountRoot" }
New-Item -ItemType Directory $mountRoot | Out-Null
Resize-Partition -DiskNumber $disk.Number -PartitionNumber $d.PartitionNumber -Size $remaining
$types = if (([int]$env:BLOCK % 2) -eq 1) { 'ReFS','NTFS' } else { 'NTFS','ReFS' }
foreach ($fs in $types) {
    $dir = New-Item -ItemType Directory "$mountRoot\$fs"
    $p = New-Partition -DiskNumber $disk.Number -Size $size
    if ($p.IsBoot -or $p.IsSystem -or $p.PartitionNumber -eq $d.PartitionNumber -or
        $p.DiskNumber -ne $disk.Number -or $p.Size -ne $size) { throw 'Unexpected newly allocated partition' }
    $formatted = Format-Volume -Partition $p -FileSystem $fs -AllocationUnitSize 4096 -NewFileSystemLabel "study-$fs" -Confirm:$false
    Add-PartitionAccessPath -DiskNumber $p.DiskNumber -PartitionNumber $p.PartitionNumber -AccessPath "$($dir.FullName)\"
    $check = Get-Volume -FilePath "$($dir.FullName)\"
    if ($formatted.FileSystem -ne $fs -or $check.UniqueId -ne $formatted.UniqueId -or
        $check.AllocationUnitSize -ne 4096) { throw "Mount verification failed for $fs" }
}
$hw['diskBus'] = [string]$disk.BusType
$hw['diskModel'] = $disk.FriendlyName
$hw['diskBytes'] = $disk.Size
$hw | ConvertTo-Json -Depth 6 | Set-Content "$evidence\inventory.json"
if ($null -eq $mp.RealTimeProtectionEnabled) { throw 'Defender state unknown' }
if ($mp.RealTimeProtectionEnabled) {
    $mpcmd = Get-ChildItem "$env:ProgramData\Microsoft\Windows Defender\Platform\*\MpCmdRun.exe" |
        Sort-Object FullName -Descending | Select-Object -First 1
    if (!$mpcmd) { throw 'Cannot verify effective Defender exclusions' }
    foreach ($path in @('C:\matched-storage-temp',$mountRoot)) {
        if (!(Test-Path $path)) { New-Item -ItemType Directory $path | Out-Null }
        & $mpcmd.FullName -CheckExclusion -Path $path
        if ($LASTEXITCODE -ne 0) { throw "Original data or temp volume lacks required exclusion: $path" }
    }
    # Mount points can cross the boundary of the hosted image's existing D: exclusion.
    # Mirror that baseline only for our two new scratch volumes, identically in all four cells.
    foreach ($fs in $types) {
        $path = "$mountRoot\$fs"
        $part = Get-Partition -DiskNumber $disk.Number | Where-Object { $_.AccessPaths -contains "$path\" }
        if (@($part).Count -ne 1 -or $part.PartitionNumber -eq $d.PartitionNumber) { throw 'Cannot identify scratch volume' }
        Add-MpPreference -ExclusionPath $path
        $probe = New-Item -ItemType Directory "$path\exclusion-check"
        & $mpcmd.FullName -CheckExclusion -Path $probe.FullName
        if ($LASTEXITCODE -ne 0) {
            # Defender canonicalizes mounted folders to volume devices on some images.
            $letter = if ($fs -eq 'NTFS') { 'R' } else { 'S' }
            if (Get-PSDrive $letter -ErrorAction SilentlyContinue) { throw "Scratch drive letter occupied: $letter" }
            $alias = "${letter}:\"
            Add-PartitionAccessPath -DiskNumber $disk.Number -PartitionNumber $part.PartitionNumber -AccessPath $alias
            Add-MpPreference -ExclusionPath $alias
            & $mpcmd.FullName -CheckExclusion -Path $probe.FullName
            if ($LASTEXITCODE -ne 0) { throw "Could not reproduce the original D: exclusion on $fs" }
        }
    }
}
