# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the actual Vulkan subgroup capability policy without a GPU."""
from pathlib import Path
import os, subprocess, tempfile
gpu=Path(__file__).resolve().parents[1]/'gpu/shadps4'
base=gpu/'video_core/renderer_vulkan'
i=(base/'vk_instance.h').read_text()
c=(base/'vk_compute_pipeline.cpp').read_text()
g=(base/'vk_graphics_pipeline.cpp').read_text()
assert 'u32(vk13_props.requiredSubgroupSizeStages), u32(stage)' in i
assert 'IsSubgroupSize64Supported(vk::ShaderStageFlagBits::eCompute)' in c
assert 'IsSubgroupSize64Supported(stage.stage)' in g
assert 'IsSubgroupSize64Supported() ? &subgroup_size_ci' not in c+g
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp); source=p/'test.cpp'; exe=p/'test'
    source.write_text(r'''
#include "video_core/renderer_vulkan/vk_subgroup_policy.h"
#include <cassert>
using Vulkan::CanRequireWave64;
int main() {
    constexpr unsigned vs=1, tcs=2, tes=4, gs=8, fs=16, cs=32;
    assert(CanRequireWave64(true,32,64,cs,cs));
    for(unsigned stage: {vs,tcs,tes,gs,fs})
        assert(!CanRequireWave64(true,32,64,cs,stage));
    assert(CanRequireWave64(true,32,64,cs|fs,fs));
    assert(CanRequireWave64(true,64,64,vs,vs));
    assert(!CanRequireWave64(false,32,64,cs,cs));
    assert(!CanRequireWave64(true,32,32,cs,cs));
    assert(!CanRequireWave64(true,128,128,cs,cs));
    assert(!CanRequireWave64(true,32,64,0,cs));
    assert(!CanRequireWave64(true,32,64,cs|fs,cs|fs));
    assert(!CanRequireWave64(true,32,64,cs,0));
}
'''.replace('#include <cassert>','#include <cassert>\n#include <initializer_list>'))
    subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-I',str(gpu),str(source),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
print('PASS: per-stage Wave64 capability, compute-only mask and unsupported size ranges')
