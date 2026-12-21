# SPDX-License-Identifier: GPL-2.0-or-later
# 2026-12-21: SDL3 for the Xbox package, the version of engines/CLANG64-PACKAGES.lock.txt built from its release
# source with build/xbox-sdl3/xbox_missing_imports.c linked in (three USER32/IMM32 functions the console lacks
# are resolved at run time). Checks: none of the three is imported, and every export of the MSYS2 SDL3.dll the
# runtime was linked against is present.
param(
    [Parameter(Mandatory = $true)][string]$MsysRoot,
    [Parameter(Mandatory = $true)][string]$OutDirectory
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$bin = Join-Path (Resolve-Path -LiteralPath $MsysRoot).Path 'clang64\bin'
$env:PATH = "$bin;$env:PATH"
$reader = Join-Path $bin 'llvm-readobj.exe'
$line = Select-String -LiteralPath (Join-Path $root 'engines\CLANG64-PACKAGES.lock.txt') -Pattern '^mingw-w64-clang-x86_64-sdl3 ' | Select-Object -First 1
if (-not $line) { throw 'sdl3 is not in the lock' }
$version = (($line.Line -split '\s+')[1] -split '-')[0]
$work = Join-Path $env:TEMP "xstation-sdl3-$version"
Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $work | Out-Null
$tarball = Join-Path $work "SDL3-$version.tar.gz"
Invoke-WebRequest -Uri "https://github.com/libsdl-org/SDL/releases/download/release-$version/SDL3-$version.tar.gz" -OutFile $tarball -UseBasicParsing -MaximumRetryCount 3 -RetryIntervalSec 5
Write-Output "SDL3 $version source sha256: $((Get-FileHash $tarball -Algorithm SHA256).Hash)"
& tar -xzf $tarball -C $work
if ($LASTEXITCODE -ne 0) { throw 'SDL3 source extraction failed' }
$source = Join-Path $work "SDL3-$version"
$shim = Join-Path $work 'xbox_missing_imports.o'
& clang -O2 -c (Join-Path $PSScriptRoot 'xbox-sdl3\xbox_missing_imports.c') -o $shim
if ($LASTEXITCODE -ne 0) { throw 'Shim compile failed' }
$build = Join-Path $work 'build'
& cmake -S $source -B $build -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ `
    -DSDL_SHARED=ON -DSDL_STATIC=OFF -DSDL_TEST_LIBRARY=OFF -DSDL_TESTS=OFF -DSDL_EXAMPLES=OFF "-DCMAKE_SHARED_LINKER_FLAGS=$($shim -replace '\\','/')"
if ($LASTEXITCODE -ne 0) { throw 'SDL3 configure failed' }
& cmake --build $build --parallel
if ($LASTEXITCODE -ne 0) { throw 'SDL3 build failed' }
$dll = Join-Path $build 'SDL3.dll'
$imports = & $reader --coff-imports $dll | Out-String
foreach ($name in 'CreateIconFromResourceEx','GetRawInputBuffer','ImmGetIMEFileNameA') {
    if ($imports -match "Symbol: $name\b") { throw "SDL3.dll still imports $name" }
}
$exports = { param($f) & $reader --coff-exports $f | Select-String '^\s+Name: (\S+)' | ForEach-Object { $_.Matches[0].Groups[1].Value } }
$theirs = & $exports (Join-Path $bin 'SDL3.dll'); $ours = @{}; foreach ($e in (& $exports $dll)) { $ours[$e] = $true }
$lacking = @($theirs | Where-Object { -not $ours.ContainsKey($_) })
if ($lacking) { throw "Rebuilt SDL3.dll lacks exports of the MSYS2 one: $($lacking -join ', ')" }
New-Item -ItemType Directory -Force $OutDirectory | Out-Null
Copy-Item -LiteralPath $dll -Destination (Join-Path $OutDirectory 'SDL3.dll') -Force
Write-Output "SDL3 $version for Xbox: $($theirs.Count) exports kept; the three missing functions resolved at run time"
