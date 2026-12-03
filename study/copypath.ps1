$ErrorActionPreference = 'Stop'
$out = [Collections.Generic.List[object]]::new()
$bytes = [byte[]]::new(16MB)
[Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
foreach ($drive in 'R','S') {
    $base = "${drive}:\study\copy-probe"
    [void][IO.Directory]::CreateDirectory($base)
    [IO.File]::WriteAllBytes("$base\source.bin",$bytes)
}
foreach ($pair in -1..11) {
    $drives = if (($pair + [int]$env:BLOCK) % 2 -eq 0) { 'R','S' } else { 'S','R' }
    foreach ($drive in $drives) {
        $base = "${drive}:\study\copy-probe"
        $source = "$base\source.bin"
        $dest = "$base\copy-$pair.bin"
        $watch = [Diagnostics.Stopwatch]::StartNew()
        [IO.File]::Copy($source,$dest)
        $watch.Stop()
        if ((Get-Item $dest).Length -ne $bytes.Length) { throw 'Incorrect copy length' }
        if ($pair -eq 0 -and $drive -eq 'S') {
            fsutil file queryExtentsAndRefCounts $dest | Set-Content evidence\clone-proof.txt
            if ($LASTEXITCODE) {throw 'Cannot inspect ReFS extent reference counts'}
        }
        if ($pair -ge 0) { $out.Add(@{drive=$drive;pair=$pair;ms=$watch.Elapsed.TotalMilliseconds}) }
    }
}
$out | ConvertTo-Json | Set-Content evidence\copies.json
