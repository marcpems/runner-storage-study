$ErrorActionPreference='Stop'
$rows=@()
$buffer=[byte[]]::new(16MB)
[Security.Cryptography.RandomNumberGenerator]::Fill($buffer)
foreach($pair in 0..7) {
    foreach($offset in 0..3) {
        $mode=@('normal','flushed','stream','flushed-stream')[($offset+$pair+[int]$env:BLOCK)%4]
        $ds=if (($pair+$offset+[int]$env:BLOCK)%2) {'S','R'}else{'R','S'}
        foreach($d in $ds) {
            $base="${d}:\study\flush"
            [void][IO.Directory]::CreateDirectory($base)
            $src="$base\source-$pair-$mode.bin"
            $dst="$base\copy-$pair-$mode.bin"
            $timer=[Diagnostics.Stopwatch]::StartNew()
            $f=[IO.File]::OpenWrite($src)
            try {
                $f.Write($buffer,0,$buffer.Length)
                $writeMs=$timer.Elapsed.TotalMilliseconds
                if ($mode -like 'flushed*') {$f.Flush($true)}
            } finally { $f.Dispose() }
            $closedMs=$timer.Elapsed.TotalMilliseconds
            if ($mode -like '*stream') {
                $i=[IO.File]::OpenRead($src)
                try {
                    $o=[IO.File]::Create($dst)
                    try { $i.CopyTo($o,1MB) } finally { $o.Dispose() }
                } finally { $i.Dispose() }
            } else {
                [IO.File]::Copy($src,$dst)
            }
            $ms=$timer.Elapsed.TotalMilliseconds
            if((Get-Item $dst).Length -ne $buffer.Length){throw 'Bad copy'}
            $refs=$null
            if ($d -eq 'S' -and !$pair){
                $txt=fsutil file queryExtentsAndRefCounts $dst
                if($LASTEXITCODE){throw 'Extent query failed'}
                $refs=@(foreach($line in $txt){if($line -match 'Ref:\s*0x(\w+)'){[Convert]::ToInt64($Matches[1],16)}})
                if(!$refs.Count){throw 'Missing extent reference counts'}
            }
            $rows+=@{fs=$d;mode=$mode;pair=$pair;write=$writeMs;flushClose=$closedMs-$writeMs;copy=$ms-$closedMs;total=$ms;refs=$refs}
        }
    }
}
$rows|ConvertTo-Json -Depth 4|Set-Content evidence\flush.json
