# SPDX-License-Identifier: GPL-2.0-or-later
"""Check the standalone build boundary without building the runtime."""
from pathlib import Path
import unittest
root = Path(__file__).resolve().parents[3]
class Isolation(unittest.TestCase):
    def test_cmake(self):
        cm = (root / 'source/CMakeLists.txt').read_text()
        common = cm.split('set(host_sources ',1)[1].split(')',1)[0].split()
        self.assertEqual(set(common), {'native_cache_bridge.cpp','game_app.cpp','usb_files.cpp'})
        standalone, other = cm.split('if(XSTATION_DETROIT_STANDALONE)',1)[1].split('endif()',2)[:2]
        self.assertIn('set(app_manifest Detroit.appxmanifest)', standalone)
        self.assertIn('else()', standalone)
        self.assertIn('pkg_keys.h', standalone.split('else()',1)[1])
        self.assertIn('pkg_extract.cpp', other)
    def test_scripts(self):
        script = (root / 'build/build-detroit.ps1').read_text()
        self.assertNotIn('PkgKeysDirectory', script)
        launcher = (root / 'build/build-launcher.ps1').read_text()
        self.assertIn("if (-not $DetroitStandalone) {", launcher)
        self.assertIn("$keys = ''", launcher)
    def test_host(self):
        host = (root / 'source/game_app.cpp').read_text()
        self.assertIn('#ifndef XSTATION_DETROIT_STANDALONE\n        if(engineId==L"CUSA02343")', host)
        self.assertIn('#ifdef XSTATION_DETROIT_STANDALONE\n        titleId=L"CUSA08344";', host)
    def test_detroit_compute_denylist_is_opt_in(self):
        engine = root / 'engines/CUSA08344'
        entry = (engine / 'src/tlou194_uwp_entry.c').read_text()
        defaults = (engine / 'defaults/bb-env.txt').read_text()
        consumer = (engine / 'gpu/shadps4/video_core/renderer_vulkan/vk_compute_pipeline.cpp').read_text()
        self.assertNotRegex(entry, r'\bset\s*\(\s*"BB_NO_CREATE_CS"\s*,')
        self.assertNotRegex(defaults, r'(?m)^\s*BB_NO_CREATE_CS\s*=')
        self.assertIn('std::getenv("BB_NO_CREATE_CS")', consumer)
        self.assertIn('dispatches are skipped', consumer)
if __name__ == '__main__':
    unittest.main()
