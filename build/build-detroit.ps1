# SPDX-License-Identifier: GPL-2.0-or-later
# Assemble only Detroit from existing matching runtime/Dozen builds.
param(
    [Parameter(Mandatory = $true)][string]$MsysRoot,
    [Parameter(Mandatory = $true)][string]$PkgKeysDirectory,
    [switch]$BuildComponents,
    [string]$WslDistribution = 'Ubuntu',
    [string]$MesonPath = 'meson',
    [ValidateRange(1,32)][int]$Jobs = 3
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
if ($BuildComponents) {
    & (Join-Path $PSScriptRoot 'build-runtimes.ps1') -MsysRoot $MsysRoot -Titles CUSA08344 -Jobs $Jobs
    $linuxRoot = (& wsl.exe -d $WslDistribution -- wslpath -a $root).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $linuxRoot) { throw 'Cannot map repository into WSL.' }
    & wsl.exe -d $WslDistribution -- env "MESON=$MesonPath" bash "$linuxRoot/build/build-mesa.sh" CUSA08344 $Jobs
    if ($LASTEXITCODE -ne 0) { throw 'Detroit Dozen build failed.' }
}
# Fresh staging avoids silently packaging engines left by a previous full build.
$stage = Join-Path $root ("out\detroit-stage-" + [guid]::NewGuid().ToString('N'))
& (Join-Path $PSScriptRoot 'stage-runtimes.ps1') -MsysRoot $MsysRoot -Titles CUSA08344 -StageDirectory $stage
$engines = @(Get-ChildItem -LiteralPath (Join-Path $stage 'Engines') -Directory)
if ($engines.Count -ne 1 -or $engines[0].Name -ne 'CUSA08344') { throw 'Unexpected engine in Detroit stage.' }
foreach ($dll in @('tlou-uwp-runtime.dll','vulkan_dzn.dll')) {
    if (-not (Test-Path -LiteralPath (Join-Path $engines[0].FullName $dll) -PathType Leaf)) { throw "Missing staged $dll" }
}
& (Join-Path $PSScriptRoot 'build-launcher.ps1') -PkgKeysDirectory $PkgKeysDirectory -RuntimeStage $stage -BuildDirectory (Join-Path $root 'out\detroit-uwp') -DetroitStandalone
Write-Output "Detroit stage: $stage"
Write-Output "Detroit package output: $root\out\detroit-uwp\AppPackages (inspect and sign for local installation)"
