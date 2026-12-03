#requires -Version 7.2
[CmdletBinding()]
param([Parameter(Mandatory)][string]$Id, [Parameter(Mandatory)][string]$Root)
& "$PSScriptRoot\adapter.ps1" -Phase build -Id $Id -Root $Root
