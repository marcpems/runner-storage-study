param([Parameter(Mandatory)][string]$Id, [Parameter(Mandatory)][string]$Root)
$ErrorActionPreference = 'Stop'
& python -I -B "$PSScriptRoot\adapter.py" build $Id $Root
if ($LASTEXITCODE -ne 0) { throw "Node workload failed ($LASTEXITCODE)" }
