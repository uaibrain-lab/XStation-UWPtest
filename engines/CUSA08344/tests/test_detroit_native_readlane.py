# SPDX-License-Identifier: GPL-2.0-or-later
"""Check the real ReadLane emitter and capability collection with a small CPU stub."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

gpu = Path(__file__).resolve().parents[1] / 'gpu/shadps4'
warp = Path(sys.argv[1]) if len(sys.argv) == 3 else gpu / 'shader_recompiler/backend/spirv/emit_spirv_warp.cpp'
info = Path(sys.argv[2]) if len(sys.argv) == 3 else gpu / 'shader_recompiler/ir/passes/shader_info_collection_pass.cpp'
w, i = warp.read_text(), info.read_text()
start = w.index('Id EmitReadLane(')
end = w.index('Id EmitWriteLane(', start) if 'Id EmitWriteLane(' in w else len(w)
emitter = w[start:end]
start = i.index('case IR::Opcode::Shuffle:')
end = i.index('case IR::Opcode::WriteLane:', start) if 'case IR::Opcode::WriteLane:' in i else len(i)
collector = i[start:end]
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp)
    c, exe = p / 'lane.cpp', p / 'lane'
    c.write_text(r'''
#include <cassert>
#include <cstdint>
using Id = unsigned;
struct EmitContext {
    Id U32[2]{0, 32};
    unsigned broadcasts = 0, shuffles = 0;
    Id OpGroupNonUniformBroadcast(Id, Id, Id v, Id lane) { ++broadcasts; return v+lane; }
    Id OpGroupNonUniformShuffle(Id type, Id scope, Id v, Id lane) {
        assert(type == 32 && scope == 3); ++shuffles; return v+lane;
    }
};
Id SubgroupScope(EmitContext&) {return 3;}
''' + emitter + r'''
namespace IR {
enum class Opcode {Shuffle, ShuffleXor, ReadLane, ReadFirstLane};
enum class Attribute {IsHelperInvocation};
}
enum class SwStage {Compute, Fragment};
struct Info {
    bool uses_group_shuffle = false, uses_group_ballot = false;
    SwStage sw_stage;
    struct Loads {bool helper = false; void Set(IR::Attribute, int) {helper = true;}} loads;
};
static void visit(Info& info, IR::Opcode op) {switch(op) {
''' + collector + r'''
}}
int main() {
    EmitContext ctx;
    for (Id lane : {0u, 7u, 31u, 63u}) assert(EmitReadLane(ctx, 100, lane) == 100+lane);
    assert(ctx.shuffles == 4 && ctx.broadcasts == 0);
    for (auto stage : {SwStage::Compute, SwStage::Fragment}) {
        Info read{false,false,stage}; visit(read, IR::Opcode::ReadLane);
        assert(read.uses_group_shuffle && read.uses_group_ballot);
        assert(read.loads.helper == (stage == SwStage::Fragment));
        Info first{false,false,stage}; visit(first, IR::Opcode::ReadFirstLane);
        assert(!first.uses_group_shuffle && first.uses_group_ballot);
        assert(first.loads.helper == (stage == SwStage::Fragment));
        Info shuffle{false,false,stage}; visit(shuffle, IR::Opcode::Shuffle);
        assert(shuffle.uses_group_shuffle && !shuffle.uses_group_ballot);
    }
}
'''.replace('#include <cassert>', '#include <cassert>\n#include <initializer_list>'))
    subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++17', '-include', 'initializer_list', str(c), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True, cwd=tmp)
if len(sys.argv) == 1:
    backend = (gpu / 'shader_recompiler/backend/spirv/emit_spirv.cpp').read_text()
    assert 'if (info.uses_group_shuffle)' in backend
    assert 'ctx.AddCapability(spv::Capability::GroupNonUniformShuffle);' in backend
print('PASS: ReadLane uses shuffle; capability collection and ReadFirstLane preserved')
