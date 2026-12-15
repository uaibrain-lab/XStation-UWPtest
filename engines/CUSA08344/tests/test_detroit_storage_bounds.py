# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise actual descriptor range and shared spill allocation helpers with a failing stream."""
from pathlib import Path
import os
import subprocess
import tempfile

renderer = Path(__file__).resolve().parents[1] / 'gpu/shadps4/video_core/renderer_vulkan'
source = (renderer / 'vk_rasterizer.cpp').read_text()
instance = (renderer / 'vk_instance.cpp').read_text()
assert instance.count('.shaderStorageImageReadWithoutFormat =') == 1
assert '.shaderStorageImageReadWithoutFormat = features.shaderStorageImageReadWithoutFormat' in instance
bind = source[source.index('bool Rasterizer::BindResources('):]
assert bind.index('!PrepareSharedStorage(') < bind.index('BindBuffers(')
assert source.count('StorageViewSize(instance,') == 4
ranges = source[source.index('static u64 StorageViewSize'):source.index('void Rasterizer::CollectRingBindings')]
spill = source[source.index('static bool PrepareSharedStorage'):source.index('bool Rasterizer::BindResources')]
code = r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <utility>
using u32 = uint32_t;
using u64 = uint64_t;
namespace Shader {
namespace IR { enum Type { U8=1, U16=2, U32=4 }; }
struct BufferResource {
    int used_types;
    bool special = false;
    bool IsSpecial() const { return special; }
};
}
bool True(int bits) { return bits != 0; }
struct Instance {
    bool byte = false, half = false;
    bool IsShaderInt8Supported() const { return byte; }
    bool IsStorageBuffer16Supported() const { return half; }
    u64 MaxStorageBufferRange() const { return 128; }
};
namespace vk { struct DescriptorBufferInfo { int buffer; u64 offset, range; }; }
struct Grid {
    u32 dim_x, dim_y, dim_z, stride = 512;
    u32 SharedMemSize() const { return stride; }
};
struct Stream {
    int maps = 0, commits = 0;
    bool fail = false;
    char memory[4098];
    u64 SizeBytes() const { return 4096; }
    int Handle() const { return 7; }
    std::pair<char*,u64> Map(u64 size, u64 alignment) {
        assert(size && size <= SizeBytes() && alignment == 16);
        ++maps;
        return {fail ? nullptr : memory + 1, 16};
    }
    void Commit() { ++commits; }
};
""" + ranges + spill + r"""
int main() {
    using namespace Shader::IR;
    assert(StorageViewSize({}, {U16}, 6, 8) == 8);
    assert(StorageViewSize({}, {U8}, 1, 4) == 4);
    assert(StorageViewSize({}, {U8|U16}, 7, 8) == 8);
    assert(StorageViewSize({}, {U8}, 7, 7) == 7);
    assert(StorageViewSize({}, {U8}, 129, 132) == 129);
    assert(StorageViewSize({}, {U8,true}, 7, 8) == 7);
    assert(StorageViewSize({}, {U32}, 7, 8) == 7);
    assert(StorageViewSize({true,true}, {U16}, 6, 8) == 6);
    assert(StorageViewSize({true,true}, {U8}, 5, 8) == 5);
    assert(StorageViewSize({}, {U8}, ~u64{0}, ~u64{0}) == ~u64{0});
    Stream s;
    memset(s.memory, 42, sizeof(s.memory));
    vk::DescriptorBufferInfo out{99,99,99};
    for (Grid grid : {Grid{0,1,1}, {1,0,1}, {1,1,0}, {1,1,1,0}, {3,3,1},
                      {65536,65536,1}, {~0u,~0u,~0u}, {8388609,1,1}}) {
        assert(!PrepareSharedStorage(grid,s,~u64{0},16,out));
    }
    Grid fit{2,2,2};
    assert(!PrepareSharedStorage(fit,s,4095,16,out));
    assert(s.maps == 0 && s.commits == 0);
    s.fail = true;
    assert(!PrepareSharedStorage(fit,s,4096,16,out));
    assert(s.maps == 1 && s.commits == 0 && out.buffer == 99 && s.memory[1] == 42);
    s.fail = false;
    assert(PrepareSharedStorage(fit,s,4096,16,out));
    assert(s.maps == 2 && s.commits == 1);
    assert(out.buffer == 7 && out.offset == 16 && out.range == 4096);
    assert(s.memory[0] == 42 && s.memory[4097] == 42);
    for (int i=1; i<=4096; ++i) assert(s.memory[i] == 0);
}
"""
with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp) / 'bounds.cpp'
    src.write_text(code)
    exe = src.with_suffix('')
    subprocess.run([os.getenv('CXX', 'c++'), '-std=c++20', src, '-o', exe], check=True)
    subprocess.run([exe], check=True, cwd=tmp)
print('PASS: packed tails, native ranges, 3D grid overflow, stream failure and recovery')
