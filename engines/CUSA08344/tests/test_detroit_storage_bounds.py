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


# Exercise the production stream allocator with controlled scheduler state.
buffer_source = (renderer.parent / 'buffer_cache/buffer.cpp').read_text()
prepare = buffer_source[buffer_source.index('bool StreamBuffer::PrepareMap('):
                        buffer_source.index('std::pair<u8*, u64> StreamBuffer::Map(')]
stream_code = r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <limits>
#include <numeric>
#include <vector>
using u64=uint64_t;
struct StreamBuffer {
    u64 size_bytes=64, offset=0, mapped_size=99, non_coherent_atom_size=16;
    bool is_coherent=false, ready=true;
    std::vector<int> mapped_data{1}, previous_watches{1}, current_watches{2};
    unsigned invalidation_mark=0,current_watch_cursor=3,wait_cursor=1;
    u64 wait_bound=8,requested=0;
    bool WaitPendingOperations(u64 end,bool){requested=end;return ready;}
    bool PrepareMap(u64 size,u64 alignment,bool allow_wait);
};
""" + prepare + r"""
int main(){
    const u64 max=std::numeric_limits<u64>::max();
    StreamBuffer b;
    assert(!b.PrepareMap(max,16,false)); assert(b.offset==0 && b.mapped_size==99);
    assert(!b.PrepareMap(1,max,false)); assert(b.offset==0);
    b.size_bytes=63;assert(!b.PrepareMap(63,1,false));assert(b.offset==0);
    b.size_bytes=64;b.offset=17;assert(b.PrepareMap(1,24,true));
    assert(b.offset==48&&b.mapped_size==16&&b.requested==64);
    b.offset=63;assert(b.PrepareMap(17,16,true));
    assert(b.offset==0&&b.mapped_size==32&&b.invalidation_mark==3&&b.current_watch_cursor==0);
    b.is_coherent=true;b.offset=17;assert(b.PrepareMap(5,0,true));
    assert(b.requested==22&&b.mapped_size==5);
    b.offset=63;b.ready=false;b.current_watch_cursor=2;
    assert(!b.PrepareMap(4,16,false));
    assert(b.offset==0&&b.invalidation_mark==2&&b.mapped_size==5);
    b.ready=true;assert(b.PrepareMap(4,16,false));
    assert(b.requested==4&&b.mapped_size==4);
    b.offset=1;assert(b.PrepareMap(1,max,true));assert(b.offset==0&&b.requested==1);
}
"""
with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp) / 'stream_bounds.cpp'
    src.write_text(stream_code)
    exe = src.with_suffix('')
    subprocess.run([os.getenv('CXX', 'c++'), '-std=c++20', '-fsanitize=undefined',
                    src, '-o', exe], check=True)
    subprocess.run([exe], check=True, cwd=tmp)
print('PASS: stream reservation overflow, alignment, wrap and retry (9 scenarios)')
