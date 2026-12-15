# SPDX-License-Identifier: GPL-2.0-or-later
"""Skipped GPU work reaches the UWP host: renderer bridge, Detroit export, optional host lookup."""
from pathlib import Path
import re, sys
root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
cache = (root / 'engines/CUSA08344/gpu/shadps4/video_core/renderer_vulkan/vk_pipeline_cache.cpp').read_text()
entry = (root / 'engines/CUSA08344/src/tlou194_uwp_entry.c').read_text()
host = (root / 'source/game_app.cpp').read_text()

bridge = cache[cache.index('extern "C" uint32_t xstation_gpu_skipped_work(uint64_t* out, uint32_t count) {'):]
assert 'Vulkan::SkippedWork::Global().Snapshot()' in bridge
assert 'totals.skips[0], totals.distinct[0], totals.skips[1]' in bridge
assert 'count < 4 ? count : 4' in bridge and 'if (!out)' in bridge
assert '__declspec(dllexport) uint32_t __cdecl xstation_skipped_work(uint64_t*out,uint32_t count){return xstation_gpu_skipped_work(out,count);}' in entry
# Other titles' runtimes do not export it; the host must treat it as optional.
for title in ('CUSA00552', 'CUSA07408', 'CUSA02343'):
    other = root / f'engines/{title}/src/tlou194_uwp_entry.c'
    if other.exists():
        assert 'xstation_skipped_work' not in other.read_text(), title
assert 'GetProcAddress(runtimeModule,"xstation_skipped_work")' in host
use = host[host.index('if(skippedWorkStatus && skippedWorkStatus(skipped,4)==4){'):]
use = use[:use.index('hud.Text(')]
assert 'Log("gpu_skipped_work shader_skips="' in use and 'if(skips!=loggedSkips)' in use
assert 'hud.Text(label+shaderLabel+skippedLabel);' in host
# The CSV header shared by all titles is unchanged.
assert host.count('tick_ms,app_usage_bytes,app_limit_bytes,phase,private_commit_bytes,') == 1
assert 'skipped' not in re.search(r'memoryLog<<"tick_ms[^\n]*', host).group(0)
print('PASS: skipped GPU work telemetry (bridge, Detroit-only export, optional host HUD/log)')
