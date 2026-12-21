#!/usr/bin/env python3
"""The Detroit package is staged from the locked CLANG64 versions, and the console can name missing system imports."""
from pathlib import Path
root = Path(__file__).resolve().parents[3]
wf = (root / '.github/workflows/detroit-package.yml').read_text()
assert wf.index('Pin CLANG64 packages to engines/CLANG64-PACKAGES.lock.txt') < wf.index('build-runtimes.ps1')
assert wf.index('stage-runtimes.ps1 -MsysRoot') < wf.index('xbox-system-imports.ps1') < wf.index('cmake -S source')
for need in ("'system-imports.txt'", "'MSIMG32.dll'", "'gdiplus.dll'"):
    assert need in wf, need
pin = (root / 'build/msys-pin-lock.ps1').read_text()
assert "throw \"Lock versions no longer in the MSYS2 repository" in pin and 'Installed versions differ from the lock' in pin
lock = (root / 'engines/CLANG64-PACKAGES.lock.txt').read_text().split('\n')
assert 'mingw-w64-clang-x86_64-sdl3 3.4.18-1' in lock and 'mingw-w64-clang-x86_64-openssl 3.6.5-1' in lock
imports = (root / 'build/xbox-system-imports.ps1').read_text()
assert "$stubbed = @{ 'msimg32.dll' = 0; 'gdiplus.dll' = 1 }" in imports and 'must not import anything' in imports
app = (root / 'source/game_app.cpp').read_text()
diag = app[app.index('void DiagnoseDependencies() {'):]
assert diag.index('CheckSystemImports();') < diag.index('dependency-loads.csv')
assert 'FindFirstFileExW((installed+L"\\\\*.dll").c_str()' in diag
assert 'const DWORD runtimeLoadError=runtimeModule ? 0 : GetLastError();' in app
assert wf.index('stage-runtimes.ps1 -MsysRoot') < wf.index('build-sdl3-xbox.ps1') < wf.index('xbox-system-imports.ps1')
sdl = (root / 'build/build-sdl3-xbox.ps1').read_text()
assert "foreach ($name in 'CreateIconFromResourceEx','GetRawInputBuffer','ImmGetIMEFileNameA')" in sdl and 'lacks exports of the MSYS2 one' in sdl
shim = (root / 'build/xbox-sdl3/xbox_missing_imports.c').read_text()
for n in ('CreateIconFromResourceEx', 'GetRawInputBuffer'):
    assert f'void *__imp_{n} = (void *)xs_{n};' in shim, n
assert 'UINT WINAPI ImmGetIMEFileNameA(HKL layout, LPSTR name, UINT length) {' in shim and '#include <imm.h>' not in shim
# Dozen's instance needs the DXIL validator; the shipped one is the release detroit-dxil.yml validates with.
assert "DXC_TAG: v1.8.2502" in wf and "Copy-Item out/dxc/dxil.dll (Join-Path $stage 'dxil.dll')" in wf
assert 'DXC_TAG: v1.8.2502' in (root / '.github/workflows/detroit-dxil.yml').read_text()
# The download holds only the files that are installed.
assert 'name: detroit-uwp-package\n          path: x/out/install/' in wf
print('PASS: Detroit package pins, SDL3 for Xbox, system import check, install-only download')
