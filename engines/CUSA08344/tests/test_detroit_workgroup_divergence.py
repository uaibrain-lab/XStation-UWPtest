# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile the actual divergence classifier with a minimal IR graph and test both call sites."""
from pathlib import Path
import os, subprocess, tempfile
gpu=Path(__file__).resolve().parents[1]/'gpu/shadps4'
base=gpu/'shader_recompiler/ir/passes'
wave=(base/'lower_wave64_pass.cpp').read_text()
lds=(base/'shared_memory_barrier_pass.cpp').read_text()
assert 'IsWorkgroupDivergent(node.data.if_node.cond)' in wave
assert 'IsWorkgroupDivergent(node.data.repeat.cond)' in lds
assert 'IsWorkgroupDivergent(node.data.break_node.cond)' in lds
assert 'IsWorkgroupDivergent(cond)' in lds
assert "return env && env[0] == '1';" in lds
import re
assert int(re.search(r'ShaderBinaryVersion = (\d+)u;', (gpu/'video_core/renderer_vulkan/vk_pipeline_serialization.cpp').read_text()).group(1)) >= 51
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp);stub=p/'shader_recompiler/ir';stub.mkdir(parents=True)
    (stub/'breadth_first_search.h').write_text(r'''
#pragma once
#include <optional>
#include <cstddef>
#include <vector>
namespace Shader::IR {
enum class Attribute {GlobalInvocationId,LocalInvocationId,LocalInvocationIndex,SubgroupLtMask,WorkgroupId,WorkgroupIndex};
enum class Opcode {Memtime,LaneId,GetAttributeU32,Other,Phi,Ballot,GroupAny,ReadFirstLane,ReadLane,WaveMaxU32,InverseBallot,WriteLane,SharedAtomicIAdd32,SharedAtomicIAdd64,SharedAtomicCmpSwap64,BufferAtomicIAdd32,BufferAtomicIAdd64,BufferAtomicFCmpSwap32,ImageAtomicIAdd32,ImageAtomicSMin32,ImageAtomicCmpSwap32};
struct Inst {
    Opcode op; Attribute attr{}; const Inst* child{};
    Opcode GetOpcode() const{return op;}
    struct ArgValue {
        IR::Attribute attr; unsigned value{};
        IR::Attribute Attribute() const{return attr;}
        bool operator!=(const ArgValue& other) const{return attr!=other.attr || value!=other.value;}
    };
    std::vector<unsigned> incoming{};
    size_t NumArgs() const{return incoming.size();}
    ArgValue Arg(int i) const{return {attr,incoming.empty()?0:incoming.at(i)};}
};
struct U1 {
    const IR::Inst* i{};
    bool IsImmediate() const{return !i;}
    const IR::Inst* Inst() const{return i;}
};
template<class P> std::optional<bool> BreadthFirstSearch(const Inst* i,P p){
    for(;i;i=i->child){if(auto result=p(i))return result;}return std::nullopt;
}
}
''')
    c=p/'test.cpp';exe=p/'test'
    c.write_text(r'''
#include "shader_recompiler/ir/passes/workgroup_divergence.h"
#include <cassert>
using namespace Shader;
using namespace Shader::Optimization;
int main(){
    assert(!IsWorkgroupDivergent(IR::U1{}));
    const IR::Inst phi{IR::Opcode::Phi,{},nullptr,{0,1}};
    const IR::Inst phi_same{IR::Opcode::Phi,{},nullptr,{7,7}};
    const IR::Inst phi_use{IR::Opcode::Other,{},&phi};
    assert(IsWorkgroupDivergent({&phi}));
    assert(IsWorkgroupDivergent({&phi_use}));
    assert(!IsWorkgroupDivergent({&phi_same}));
    for(auto op:{IR::Opcode::Ballot,IR::Opcode::GroupAny,IR::Opcode::ReadFirstLane,IR::Opcode::ReadLane,IR::Opcode::WaveMaxU32,IR::Opcode::InverseBallot}){
        const IR::Inst subgroup{op};
        const IR::Inst expression{IR::Opcode::Other,{},&subgroup};
        assert(IsWorkgroupDivergent({&subgroup}));
        assert(IsWorkgroupDivergent({&expression}));
    }
    const IR::Inst lane{IR::Opcode::LaneId};
    assert(IsWorkgroupDivergent({&lane}));
    for(auto attr:{IR::Attribute::GlobalInvocationId,IR::Attribute::LocalInvocationId,
                   IR::Attribute::LocalInvocationIndex,IR::Attribute::SubgroupLtMask}){
        const IR::Inst leaf{IR::Opcode::GetAttributeU32,attr};
        const IR::Inst expression{IR::Opcode::Other,{},&leaf};
        assert(IsWorkgroupDivergent({&expression}));
    }
    for(auto attr:{IR::Attribute::WorkgroupId,IR::Attribute::WorkgroupIndex}){
        const IR::Inst leaf{IR::Opcode::GetAttributeU32,attr};
        assert(!IsWorkgroupDivergent({&leaf}));
    }
    // Each result can differ despite uniform explicit operands.
    for(auto op:{IR::Opcode::WriteLane,IR::Opcode::SharedAtomicIAdd32,
                 IR::Opcode::SharedAtomicIAdd64,IR::Opcode::SharedAtomicCmpSwap64,
                 IR::Opcode::BufferAtomicIAdd32,IR::Opcode::BufferAtomicIAdd64,
                 IR::Opcode::BufferAtomicFCmpSwap32,IR::Opcode::ImageAtomicIAdd32,
                 IR::Opcode::ImageAtomicSMin32,IR::Opcode::ImageAtomicCmpSwap32}){
        const IR::Inst producer{op};
        const IR::Inst condition{IR::Opcode::Other,{},&producer};
        assert(IsWorkgroupDivergent({&producer}));
        assert(IsWorkgroupDivergent({&condition}));
    }
}
''')
    subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-I',str(p),'-I',str(gpu),str(c),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
print('PASS: lane/local/global index divergence, uniform workgroup IDs, atomic/WriteLane divergence and both pass guards')


def test_loop_exit(source):
    start = source.index('static NodeSet FindDivergentLoops(')
    end = source.index('static constexpr u32 GcnSubgroupSize', start) if 'static constexpr u32 GcnSubgroupSize' in source else len(source)
    helper = source[start:end]
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        c = p / 'loop.cpp'
        exe = p / 'loop'
        c.write_text(r'''
#include <cassert>
#include <cstddef>
#include <unordered_set>
#include <vector>
#define ASSERT(x) assert(x)
namespace IR {
struct Block {};
struct AbstractSyntaxNode {
    enum class Type {Block, If, EndIf, Loop, Repeat, Break};
    struct Data {
        struct {bool cond;} if_node;
        struct {bool cond; Block* merge;} repeat, break_node;
    } data{};
    Type type{};
};
using AbstractSyntaxList = std::vector<AbstractSyntaxNode>;
}
using NodeSet = std::unordered_set<const IR::Block*>;
static bool IsWorkgroupDivergent(bool cond) {return cond;}
''' + helper + r'''
using Type = IR::AbstractSyntaxNode::Type;
static IR::AbstractSyntaxNode node(Type type, bool divergent = false, IR::Block* merge = nullptr) {
    IR::AbstractSyntaxNode n{};
    n.type = type;
    n.data.if_node.cond = divergent;
    n.data.repeat = {divergent, merge};
    n.data.break_node = {divergent, merge};
    return n;
}
int main() {
    IR::Block a, b;
    auto i = [](bool d){return node(Type::If, d);};
    const auto end = node(Type::EndIf);
    auto br = [](IR::Block* target, bool d = false){return node(Type::Break, d, target);};
    auto rep = [](IR::Block* target, bool d = false){return node(Type::Repeat, d, target);};
    assert(FindDivergentLoops({node(Type::Loop), i(true), br(&a), end, rep(&a)}).count(&a));
    assert(FindDivergentLoops({node(Type::Loop), i(false), br(&a), end, rep(&a)}).empty());
    assert(FindDivergentLoops({node(Type::Loop), i(true), i(false), br(&a), end, end, rep(&a)}).count(&a));
    assert(FindDivergentLoops({node(Type::Loop), i(true), end, br(&a), rep(&a)}).empty());
    assert(FindDivergentLoops({node(Type::Loop), br(&a, true), rep(&a)}).count(&a));
    assert(FindDivergentLoops({node(Type::Loop), rep(&a, true)}).count(&a));
    const auto nested = FindDivergentLoops({node(Type::Loop), node(Type::Loop), i(true), br(&b), end, rep(&b), br(&a), rep(&a)});
    assert(nested.count(&b) && !nested.count(&a));
}
''')
        subprocess.run([os.environ.get('CXX','c++'), '-std=c++17', str(c), '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    print('PASS: LDS divergent loop exits under enclosing if, uniform exits and nested targets')

test_loop_exit(lds)

def test_lds_block_tail(source):
    start = source.index('static bool IsLoadShared(')
    end = source.index('using NodeSet', start) if 'using NodeSet' in source else len(source)
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        c = p / 'tail.cpp'
        exe = p / 'tail'
        c.write_text(r'''
#include <cassert>
#include <list>
#include <vector>
#include <cstdint>
using u32 = uint32_t;
namespace IR {
enum class Opcode {Other, LoadSharedU16, LoadSharedU32, LoadSharedU64,
    SharedAtomicIAdd32, SharedAtomicCmpSwap64, WriteSharedU16, WriteSharedU32,
    WriteSharedU64, Barrier};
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
''' + source[start:end] + r'''
using O = IR::Opcode;
static void check(std::initializer_list<O> input, std::initializer_list<O> expected) {
    IR::Block block;
    for (auto op : input) block.instructions.push_back({op});
    EmitBarrierInBlock(&block);
    std::vector<O> actual;
    for (const auto& inst : block.instructions) actual.push_back(inst.op);
    assert(actual == std::vector<O>(expected));
}
int main() {
    check({}, {});
    check({O::Other}, {O::Other});
    check({O::WriteSharedU32}, {O::WriteSharedU32, O::Barrier});
    check({O::LoadSharedU32}, {O::LoadSharedU32, O::Barrier});
    check({O::WriteSharedU32, O::LoadSharedU32}, {O::WriteSharedU32, O::Barrier, O::LoadSharedU32, O::Barrier});
    check({O::LoadSharedU32, O::WriteSharedU32}, {O::LoadSharedU32, O::Barrier, O::WriteSharedU32, O::Barrier});
    check({O::SharedAtomicIAdd32}, {O::SharedAtomicIAdd32, O::Barrier});
    check({O::WriteSharedU32, O::Other}, {O::WriteSharedU32, O::Other, O::Barrier});
}
''')
        subprocess.run([os.environ.get('CXX','c++'), '-std=c++17', str(c), '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    print('PASS: LDS barrier follows final shared operation and preserves intra-block hazards')

test_lds_block_tail(lds)
