# SPDX-License-Identifier: GPL-2.0-or-later
"""Standalone Detroit host finds a prepared game folder on a USB drive (read-only, no PKG work)."""
from pathlib import Path
import sys
root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
app = (root / 'source/game_app.cpp').read_text()
manifest = (root / 'source/Detroit.appxmanifest').read_text()
block = app[app.index('// 2026-12-21: no mount and no prepared game in LocalState'):]
block = block[:block.index('if(!mountedGame){ gameFolder=localGame;')]
# Only after mounts.txt and LocalState: an existing setup keeps winning.
assert app.index('std::ifstream mounts(root+L"\\\\mounts.txt")') < app.index('// 2026-12-21: no mount and no prepared game in LocalState')
assert 'if(!mountedGame && !isPrepared(localGame))' in block and 'hasGameData' in block
assert 'KnownFolders::RemovableDevices().GetFoldersAsync().get()' in block
for sub in ('L"\\\\XStation\\\\CUSA08344"', 'L"\\\\CUSA08344"'):
    assert sub in block, sub
assert 'mountedGame=true' in block and 'detroitNeedsPrepare=bestKind<3; detroitFlatLayout=bestKind==1;' in block
# Drives not listed by RemovableDevices are still tried; folders are recognised by name or by param.sfo.
assert "for(wchar_t letter=L'E';letter<=L'Z';++letter)" in block
assert 'hasId(d.cFileName)' in block and r'sfoIsDetroit(path+L"\\sce_sys\\param.sfo")' in block
assert 'const int kind=isPrepared(folder)?3:hasGameData(folder)?2:isFlat(folder)?1:0;' in block
assert 'detroitScanReport=' in block
assert 'catch(const hresult_error& e)' in block and 'Log("usb_game_scan drives="' in block
# Nothing is written to the drive and no PKG code is involved.
for banned in ('GENERIC_WRITE', 'CreateDirectory', 'ofstream', 'Pkg', 'pkg_', 'DeleteFile', 'MoveFile'):
    assert banned not in block, banned
assert 'gameDetail.Text(((usb?L"No pendrive: ":L"No console: ")+gameFolder+' in app and '+detroitScanReport).c_str());' in app
assert 'ok=DetroitSaves::OrganizeFlat(folder,moved,error);' in app
# Preparation: the dashboard's verified routine, run on a worker thread from an explicit button.
prep = app[app.index('    void PrepareGame() {'):]
prep = prep[:prep.index('\n    }\n')]
assert 'GamePrepare(L"CUSA08344",folder,engineDir,error,detail)' in prep and 'std::thread(' in prep
assert 'dispatcher.RunAsync(' in prep and 'preparing.exchange(true)' in prep
assert 'prepareButton.Click([this](const auto&,const auto&) { PrepareGame(); });' in app
cm = (root / 'source/CMakeLists.txt').read_text()
standalone = cm[cm.index('if(XSTATION_DETROIT_STANDALONE)'):cm.index('else()')]
assert 'game_prepare.cpp' in standalone and 'pkg_extract' not in standalone and 'pkg_keys' not in standalone
# The Detroit 1.00 image hash the preparation must reproduce.
assert '{L"CUSA08344", "23e1b2e1ceb22da730c23f7757872a01f7b8913f68aa386352fa7b7710346419"' in (root / 'source/game_prepare.cpp').read_text()
assert '<uap:Capability Name="removableStorage" />' in manifest
assert '<uap:FileType>.pkg</uap:FileType>' in manifest  # same USB access declaration as the dashboard
print('PASS: standalone Detroit host USB game discovery')
