# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise actual LDS barrier insertion around read-modify-write atomics."""
from pathlib import Path
import os, subprocess, sys, tempfile
path = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parents[1]/'gpu/shadps4/shader_recompiler/ir/passes/shared_memory_barrier_pass.cpp'
s = path.read_text()
start = s.index('static bool IsLoadShared(')
end = s.index('using NodeSet', start) if 'using NodeSet' in s else len(s)
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp); c = p/'atomic.cpp'; exe = p/'atomic'
    c.write_text(r'''
#include <cassert>
#include <list>
#include <vector>
#include <cstdint>
using u32 = uint32_t;
namespace IR {
enum class Opcode {Other, LoadSharedU16, LoadSharedU32, LoadSharedU64,
    SharedAtomicIAdd32, SharedAtomicCmpSwap64, WriteSharedU16, WriteSharedU32,
    WriteSharedU64, Barrier, WorkgroupMemoryBarrier, DeviceMemoryBarrier};
struct Inst {
    Opcode op;
    bool flags = false;
    Opcode GetOpcode() const { return op; }
    template<class T> T Flags() const { return flags; }
};
struct Block {
    struct InstructionList : std::list<Inst> {
        static InstructionList* active;
        static iterator s_iterator_to(Inst& inst) {
            for (auto i = active->begin(); i != active->end(); ++i)
                if (&*i == &inst) return i;
            assert(false); return active->end();
        }
    } instructions;
    InstructionList& Instructions() { InstructionList::active = &instructions; return instructions; }
    auto end() { return instructions.end(); }
};
Block::InstructionList* Block::InstructionList::active = nullptr;
struct IREmitter {
    Block& block;
    Block::InstructionList::iterator pos;
    explicit IREmitter(Block& b) : block(b), pos(b.end()) {}
    IREmitter(Block& b, Block::InstructionList::iterator i) : block(b), pos(i) {}
    void Barrier() { block.instructions.insert(pos, {Opcode::Barrier}); }
};
}
''' + s[start:end] + r'''
using O = IR::Opcode;
static void check(std::initializer_list<IR::Inst> input, std::initializer_list<O> expected) {
    IR::Block block;
    for (auto inst : input) block.instructions.push_back(inst);
    EmitBarrierInBlock(&block);
    std::vector<O> actual;
    for (const auto& inst : block.instructions) actual.push_back(inst.op);
    assert(actual == std::vector<O>(expected));
}
int main(){
    const auto W=O::WriteSharedU32, R=O::LoadSharedU32, A=O::SharedAtomicIAdd32,
               C=O::SharedAtomicCmpSwap64, B=O::Barrier;
    check({{W},{A}}, {W,B,A,B});
    check({{A},{W}}, {A,B,W,B});
    check({{R},{A}}, {R,B,A,B});
    check({{A},{R}}, {A,B,R,B});
    check({{A},{C}}, {A,B,C,B});
    check({{W},{C},{R}}, {W,B,C,B,R,B});
    check({{W},{W}}, {W,W,B});
    check({{R},{R}}, {R,R,B});
    check({{W},{A,true}}, {W,A,B});
    check({{A,true}}, {A});
    check({{C}}, {C,B});
    const auto M=O::WorkgroupMemoryBarrier, D=O::DeviceMemoryBarrier;
    check({{W},{B},{R}}, {W,B,R,B});
    check({{R},{B},{W}}, {R,B,W,B});
    check({{A},{B},{C}}, {A,B,C,B});
    check({{W},{B}}, {W,B});
    check({{A},{B},{O::Other}}, {A,B,O::Other});
    check({{B},{R},{B}}, {B,R,B});
    check({{W},{M},{R}}, {W,M,B,R,B});
    check({{R},{D},{A}}, {R,D,B,A,B});
}
''')
    subprocess.run([os.environ.get('CXX','c++'),'-std=c++17',str(c),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True,cwd=tmp)
print('PASS: LDS atomic read/write hazards, consecutive atomics, regular access, GDS exclusion and existing control barriers')
