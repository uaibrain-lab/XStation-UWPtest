# SPDX-License-Identifier: GPL-2.0-or-later
"""Standalone Detroit host finds a prepared game folder on a USB drive (read-only, no PKG work)."""
from pathlib import Path
import sys
root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
app = (root / 'source/game_app.cpp').read_text()
manifest = (root / 'source/Detroit.appxmanifest').read_text()
block = app[app.index('// 2026-12-21: no mount and no game in LocalState'):]
block = block[:block.index('if(!mountedGame) gameFolder=root+L"\\\\Games\\\\CUSA08344";')]
# Only after mounts.txt and LocalState: an existing setup keeps winning.
assert app.index('std::ifstream mounts(root+L"\\\\mounts.txt")') < app.index('// 2026-12-21: no mount and no game in LocalState')
assert 'GetFileAttributesW((root+L"\\\\Games\\\\CUSA08344\\\\"+bootName' in block
assert 'KnownFolders::RemovableDevices().GetFoldersAsync().get()' in block
for sub in ('L"\\\\XStation\\\\CUSA08344"', 'L"\\\\CUSA08344"'):
    assert sub in block, sub
assert 'boot-linked.bin' in block and 'mountedGame=true' in block
assert 'catch(const hresult_error& e)' in block and 'Log("usb_game_scan drives="' in block
# Nothing is written to the drive and no PKG code is involved.
for banned in ('CreateFile', 'ofstream', 'Pkg', 'pkg_', 'DeleteFile', 'MoveFile'):
    assert banned not in block, banned
assert 'text((L"Game: "+gameFolder).c_str(),16);' in app
assert '<uap:Capability Name="removableStorage" />' in manifest
assert '<uap:FileType>.pkg</uap:FileType>' in manifest  # same USB access declaration as the dashboard
print('PASS: standalone Detroit host USB game discovery')
