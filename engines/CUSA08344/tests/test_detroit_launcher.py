#!/usr/bin/env python3
"""Detroit standalone launcher: state, saves and focus, without changing the dashboard build's screen."""
from pathlib import Path

root = Path(__file__).resolve().parents[3]
app = (root / 'source/game_app.cpp').read_text()
ui = app[app.index('        // 2026-12-21: launcher for a TV and a controller'):]
standalone, rest = ui.split('#else\n', 1)
dashboard = rest[:rest.index('#endif\n')]

# One obvious action with focus; A presses it.
assert "root.Loaded([this](const auto&,const auto&){ FocusPrimary(); });" in standalone
for name in ['prepareButton', 'startButton', 'backupButton', 'restoreButton']:
    assert name + '.Click(' in standalone, name
assert 'RefreshLauncher();' in standalone
# The picture is the launcher's background; the loading picture only appears once Start is pressed.
assert app.index('launcherArt=Image();') < app.index('launcherShade=Border();') < app.index('root.Children().Append(info);\n        root.Loaded')
start = app[app.index('    void Start(bool cpuOnly=false) {'):]
start = start[:start.index('std::thread([this,cpuOnly]')]
assert 'if(!loadingArt) ShowLoadingArt();' in start and 'launcherArt.Visibility(Visibility::Collapsed)' in start
assert '#ifndef XSTATION_DETROIT_STANDALONE\n        if (available) ShowLoadingArt();\n#endif' in app

# The dashboard's screen is the pre-Detroit one (nothing standalone-only leaks into it).
for leaked in ['detroitNeedsPrepare', 'prepareButton', 'Detroit', 'RefreshLauncher']:
    assert leaked not in dashboard, leaked
assert 'text(L"XStation",32);' in dashboard and 'text(L"This game has no prepared image.",16);' in dashboard

# Saves: copies only before the game starts, never while it runs, and a restore asks first and keeps
# the console's saves.
refresh = app[app.index('    void RefreshLauncher() {'):app.index('    void BackupSaves() {')]
assert 'backupButton.IsEnabled(usb && local.files && !busy && !started);' in refresh
assert 'restoreButton.IsEnabled(usb && copy.files && !busy && !started);' in refresh
restore = app[app.index('    fire_and_forget RestoreSaves() {'):]
restore = restore[:restore.index('\n    }\n')]
assert 'if(started || savesBusy.exchange(true)) co_return;' in restore
assert restore.index('co_await ask.ShowAsync()') < restore.index('DetroitSaves::Replace(from,to,kept,files,error)')
assert 'ask.DefaultButton(ContentDialogButton::Close);' in restore
assert 'before-restore-%04u%02u%02u-%02u%02u%02u' in restore
backup = app[app.index('    void BackupSaves() {'):app.index('    fire_and_forget RestoreSaves() {')]
assert 'if(started || savesBusy.exchange(true)) return;' in backup
assert 'DetroitSaves::Replace(from,folder+L"\\\\savedata",L"",files,error)' in backup
# Same folder the engine writes (tlou194_uwp_entry.c: <local>\tlou-bb194-user, runtime_savedata.c: /savedata).
entry = (root / 'engines/CUSA08344/src/tlou194_uwp_entry.c').read_text()
assert 'path(user,sizeof(user),local,"tlou-bb194-user")' in entry
assert '"%s/savedata/%d/%s",runtime_file_user_dir()' in (root / 'engines/CUSA08344/src/runtime_savedata.c').read_text()
assert 'std::wstring LocalSaves() { return localPath+L"\\\\tlou-bb194-user\\\\savedata"; }' in app
assert 'localPath=root+L"\\\\Titles\\\\"+titleId;' in app
print('PASS: Detroit launcher (focus, background art, saves panel, dashboard screen unchanged)')
