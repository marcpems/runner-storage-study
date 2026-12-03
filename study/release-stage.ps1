$ErrorActionPreference='Stop'
$arch=$env:RUNNER_ARCH.ToLowerInvariant()
$hash=@{arm64='0790e3f586c2c5388ed8e293e7cef01bd0e8a2c5c68dd0a628f848b61da4b3a7';x64='a1f17aa987fc8158bc7521d284912267a0d01b7c2c4684b33c86783b5e8221cc'}[$arch]
$zip="C:\matched-storage-temp\runner-$arch.zip"
[IO.Directory]::CreateDirectory((Split-Path $zip)) | Out-Null
curl.exe -fsSL --retry 3 "https://github.com/actions/runner/releases/download/v2.338.2/actions-runner-win-$arch-2.338.2.zip" -o $zip
if ($LASTEXITCODE -or (Get-FileHash $zip).Hash -ne $hash) { throw 'Release verification failed' }
$z=[IO.Compression.ZipFile]::OpenRead($zip)
$dll=$z.GetEntry('bin/Runner.Sdk.dll')
if (!$dll) {throw 'Expected shipped assembly'}
$assembly="C:\matched-storage-temp\Runner.Sdk.dll"
[IO.Compression.ZipFileExtensions]::ExtractToFile($dll,$assembly)
$z.Dispose()
$type=[Reflection.Assembly]::LoadFrom($assembly).GetType('GitHub.Runner.Sdk.IOUtil',$true)
$rows=@()
foreach($pair in 0..2) {
    $ds=if (($pair+[int]$env:BLOCK)%2) {'S','R'}else{'R','S'}
    foreach($d in $ds) {
        $base="${d}:\study\pair-$pair"
        $src="$base\extracted"
        $dst="$base\staged"
        $clock=[Diagnostics.Stopwatch]::StartNew()
        [IO.Compression.ZipFile]::ExtractToDirectory($zip,$src)
        $extract=$clock.Elapsed.TotalSeconds
        foreach($part in 'bin','externals'){
            $type::CopyDirectory("$src\$part","$dst\$part.2.338.2",[Threading.CancellationToken]::None)
        }
        foreach($f in [IO.DirectoryInfo]::new($src).GetFiles()) {
            [void]$f.CopyTo("$dst\$($f.Name)")
        }
        $elapsed=$clock.Elapsed.TotalSeconds
        $next="$base\second"
        $repeat=[Diagnostics.Stopwatch]::StartNew()
        foreach($part in 'bin','externals'){
            $type::CopyDirectory("$src\$part","$next\$part.2.338.2",[Threading.CancellationToken]::None)
        }
        foreach($f in [IO.DirectoryInfo]::new($src).GetFiles()) {
            [void]$f.CopyTo("$next\$($f.Name)")
        }
        $repeat.Stop()
        $fileCount=0; $bytes=0L; $shared=0L
        foreach($srcFile in [IO.DirectoryInfo]::new($src).EnumerateFiles('*',[IO.SearchOption]::AllDirectories)){
            $relative=[IO.Path]::GetRelativePath($src,$srcFile.FullName) -replace '^(bin|externals)\\','$1.2.338.2\'
            $copy=Get-Item -LiteralPath "$dst\$relative"
            if ($srcFile.Length -ne $copy.Length) {throw "Size mismatch: $relative"}
            $bytes+=$copy.Length; $fileCount++
            if ($pair -eq 0) {
                if ((Get-FileHash -LiteralPath $srcFile.FullName).Hash -ne (Get-FileHash -LiteralPath $copy.FullName).Hash) {throw "Hash mismatch: $relative"}
                if ($d -eq 'S' -and $copy.Length -gt 0) {
                    $lines=fsutil file queryExtentsAndRefCounts $copy.FullName
                    if ($LASTEXITCODE) {throw "Extent query failed: $relative"}
                    foreach($line in $lines) {
                        if ($line -match 'VCN:\s*0x(\w+)\s+Clusters:\s*0x(\w+).*?Ref:\s*0x(\w+)') {
                            $start=[Convert]::ToInt64($Matches[1],16)*4096
                            $clusters=[Convert]::ToInt64($Matches[2],16)
                            if ([Convert]::ToInt64($Matches[3],16) -gt 1) {
                                $shared+=[math]::Max(0L,[math]::Min($clusters*4096,$copy.Length-$start))
                            }
                        }
                    }
                }
            }
        }
        $rows+=@{fs=$d;pair=$pair;extract=$extract;stage=$elapsed-$extract;second=$repeat.Elapsed.TotalSeconds;total=$elapsed;bytes=$bytes;files=$fileCount;shared=if($pair -eq 0){$shared}else{$null}}
        $rows | ConvertTo-Json | Set-Content evidence\stage.json
    }
}
