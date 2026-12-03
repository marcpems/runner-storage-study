$ErrorActionPreference='Stop'
$cases=@()
foreach($size in 4096,4097,65536,65537,16777216,16777217) {
    $bytes=[byte[]]::new($size)
    [Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
    foreach($pair in 0..5){
        $ds=if (($pair+[int]$env:BLOCK)%2) {'S','R'}else{'R','S'}
        foreach($d in $ds) {
            $base="${d}:\study\shapes"
            [void][IO.Directory]::CreateDirectory($base)
            $src="$base\src-$size-$pair"
            [IO.File]::WriteAllBytes($src,$bytes)
            foreach($pass in 1,2) {
                $dst="$base\dst-$size-$pair-$pass"
                $w=[Diagnostics.Stopwatch]::StartNew()
                [IO.File]::Copy($src,$dst)
                $w.Stop()
                if ((Get-Item $dst).Length -ne $size) {throw 'Copy length mismatch'}
                $cases+=@{bytes=$size;fs=$d;pair=$pair;pass=$pass;ms=$w.Elapsed.TotalMilliseconds}
            }
        }
    }
}
$cases | ConvertTo-Json | Set-Content evidence\shapes.json
