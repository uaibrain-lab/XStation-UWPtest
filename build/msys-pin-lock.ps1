# SPDX-License-Identifier: GPL-2.0-or-later
# 2026-12-21: installs the exact CLANG64 package versions of engines/CLANG64-PACKAGES.lock.txt (from the
# MSYS2 package repository's archive of old builds) over whatever the current repository installed, and
# fails if any version is unavailable or not what the lock says. The 0.1.13.0 package was staged from the
# rolling repository (SDL3 3.4.22, OpenSSL 4, abseil 2608, x265 224) and its runtime did not load on the console.
param(
    [Parameter(Mandatory = $true)][string]$MsysRoot,
    [string]$Lock = (Join-Path (Split-Path $PSScriptRoot -Parent) 'engines\CLANG64-PACKAGES.lock.txt')
)
$ErrorActionPreference = 'Stop'
$msys = (Resolve-Path -LiteralPath $MsysRoot).Path
$pacman = Join-Path $msys 'usr\bin\pacman.exe'
$cache = Join-Path $env:TEMP 'xstation-lock-packages'
New-Item -ItemType Directory -Force $cache | Out-Null
$want = [ordered]@{}
foreach ($line in Get-Content -LiteralPath $Lock) {
    if ($line -match '^\s*$') { continue }
    $name, $version = $line.Trim() -split '\s+'
    $want[$name] = $version
}
$files = [System.Collections.Generic.List[string]]::new(); $missing = @()
foreach ($name in $want.Keys) {
    $file = "$name-$($want[$name])-any.pkg.tar.zst"
    $path = Join-Path $cache $file
    $got = $false
    foreach ($base in 'https://repo.msys2.org/mingw/clang64','https://mirror.msys2.org/mingw/clang64') {
        try { Invoke-WebRequest -Uri "$base/$file" -OutFile $path -UseBasicParsing -MaximumRetryCount 3 -RetryIntervalSec 5; $got = $true; break } catch { }
    }
    if ($got) { $files.Add($path) } else { $missing += $file }
}
if ($missing) { throw "Lock versions no longer in the MSYS2 repository ($($missing.Count)): $($missing -join ', ')" }
# Signatures are not downloaded: record what was installed instead.
Get-ChildItem -LiteralPath $cache -Filter '*.pkg.tar.zst' | Get-FileHash -Algorithm SHA256 | ForEach-Object { "$($_.Hash)  $(Split-Path -Leaf $_.Path)" }
& $pacman -U --noconfirm @files  # (no --overwrite '*': the MSYS runtime expands '*' to the files in the working directory)
if ($LASTEXITCODE -ne 0) { throw 'pacman -U of the lock versions failed' }
$wrong = @()
foreach ($row in (& $pacman -Q)) {
    $name, $version = $row -split ' '
    if ($want.Contains($name) -and $want[$name] -ne $version) { $wrong += "$name $version (lock $($want[$name]))" }
}
foreach ($name in $want.Keys) { if (-not ((& $pacman -Q $name 2>$null))) { $wrong += "$name not installed" } }
if ($wrong) { throw "Installed versions differ from the lock: $($wrong -join '; ')" }
Write-Output "CLANG64 packages pinned to the lock: $($want.Count)"
