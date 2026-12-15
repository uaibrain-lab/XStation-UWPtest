# SPDX-License-Identifier: GPL-2.0-or-later
"""Test cached SPIR-V framing and nonfatal module-rejection publication guards."""
from pathlib import Path
import os, subprocess, tempfile
gpu=Path(__file__).resolve().parents[1]/'gpu/shadps4'
base=gpu/'video_core/renderer_vulkan'
s=(base/'vk_pipeline_serialization.cpp').read_text()
u=(base/'vk_shader_util.cpp').read_text()
stage=s[s.index('bool PipelineCache::LoadPipelineStage('):s.index('extern "C" void runtime_heap_checkpoint')]
assert stage.count('TryCompileCachedSPV(')==2
assert stage.count('if (!module) return false;')==2
assert stage.index('if (!module) return false;')<stage.index('program_cache.try_emplace(hash')
assert 'it_pgm.value()->modules[perm_idx].module) return false;' in stage
assert 'spec.info = &it_pgm.value()->info;' in stage
assert 'cached && module_result != vk::Result::eSuccess' in u
assert 'module_result != vk::Result::eErrorDeviceLost' in u
assert 'CompileSPVImpl(code, device, false)' in u
pipeline=(base/'vk_pipeline_cache.cpp').read_text()
assert 'return FindFreeShaderPermutation(index,' in pipeline
assert pipeline.count('if (!available) {') == 2
assert 'const size_t first_idx = *available;' in pipeline
assert 'perm_idx = *available;' in pipeline
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp);c=p/'test.cpp';exe=p/'test'
    c.write_text(r'''
#include "video_core/renderer_vulkan/vk_cached_shader.h"
#include <array>
#include <cassert>
#include <vector>
using Vulkan::HasSpirvFraming;
using Vulkan::FindFreeShaderPermutation;
int main(){
    std::array<uint32_t,7> a{0x07230203,0x10000,0,12,0,0x00020011,1};
    assert(HasSpirvFraming(a));
    assert(!HasSpirvFraming(std::span(a).first(5)));
    auto bad=a;bad[0]=0;assert(!HasSpirvFraming(bad));
    bad=a;bad[3]=0;assert(!HasSpirvFraming(bad));
    bad=a;bad[4]=1;assert(!HasSpirvFraming(bad));
    bad=a;bad[5]=0x11;assert(!HasSpirvFraming(bad));
    bad=a;bad[5]=0x00030011;assert(!HasSpirvFraming(bad));
    bad=a;bad[5]=0x000200ea;assert(!HasSpirvFraming(bad));
    bad=a;bad[5]=0x00020041;assert(!HasSpirvFraming(bad));
    bad=a;bad[5]=0x000200ac;assert(!HasSpirvFraming(bad));

    // A dense on-disk cache can have more than 64 occupied indices.
    const auto dense = [](size_t i) { return i < 130; };
    assert(FindFreeShaderPermutation(0, dense) == 130);
    assert(FindFreeShaderPermutation(64, dense) == 130);
    assert(FindFreeShaderPermutation(130, dense) == 130);
    std::vector<size_t> visited;
    assert(FindFreeShaderPermutation(7, [&](size_t i) { visited.push_back(i); return i != 10; }) == 10);
    assert((visited == std::vector<size_t>{7,8,9,10}));
    const auto max = std::numeric_limits<size_t>::max();
    assert(!FindFreeShaderPermutation(max, [](size_t) { assert(false); return true; }));
    assert(!FindFreeShaderPermutation(max-2, [](size_t) { return true; }));
    assert(FindFreeShaderPermutation(max-2, [&](size_t i) { return i != max-1; }) == max-1);
}
''')
    subprocess.run([os.environ.get('CXX','c++'),'-std=c++20','-I',str(gpu),str(c),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
print('PASS: malformed cached SPIR-V, collision-free permutation indices and cache publication guards')
