# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise actual LDS pass control flow with a minimal ASL and barrier emitter."""
from pathlib import Path
import os, subprocess, sys, tempfile

def test_partial_returns(source):
    start = source.index('using NodeSet =')
    end = source.index('} // namespace Shader::Optimization', start)
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        c, exe = p / 'returns.cpp', p / 'returns'
        c.write_text(r'''
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <unordered_set>
#include <vector>
using u32 = uint32_t;
#define ASSERT(x) assert(x)
namespace IR {
using U1 = bool;
struct Inst {};
static bool IsPhi(const Inst&) { return false; }
struct Block {
    std::vector<Inst> insts;
    int head = 0, body = 0;
    auto& Instructions() { return insts; }
    const auto& Instructions() const { return insts; }
};
struct IREmitter {
    Block& block;
    IREmitter(Block& b, std::vector<Inst>::iterator) : block(b) {}
    void Barrier() { ++block.head; }
};
struct AbstractSyntaxNode {
    enum class Type {Block, If, EndIf, Loop, Repeat, Break, Return, Unreachable};
    struct Data {
        Block* block{};
        struct {bool cond{}; Block* merge{};} if_node, repeat, break_node;
        struct {Block* merge{};} end_if, loop;
    } data{};
    Type type{};
};
using AbstractSyntaxList = std::vector<AbstractSyntaxNode>;
}
enum class HwStage {Compute};
struct RuntimeInfo { struct {struct {u32 shared_memory_size=32; u32 workgroup_size[3]={64,1,1};} cs;} hw; };
struct Profile {bool needs_lds_barriers=true;};
namespace IR {struct Program {struct {HwStage hw_stage=HwStage::Compute;} info; AbstractSyntaxList syntax_list;};}
static bool IsWorkgroupDivergent(bool cond) {return cond;}
static bool IsLoadShared(const IR::Inst&) {return false;}
static bool IsWriteShared(const IR::Inst&) {return false;}
static void EmitBarrierInBlock(IR::Block* b) {++b->body;}
''' + source[start:end] + r'''
using T = IR::AbstractSyntaxNode::Type;
static IR::AbstractSyntaxNode n(T type, IR::Block* b=nullptr, bool d=false) {
    IR::AbstractSyntaxNode node{};
    node.type=type; node.data.block=b;
    node.data.if_node={d,b}; node.data.repeat={d,b}; node.data.break_node={d,b};
    node.data.end_if.merge=b; node.data.loop.merge=b;
    return node;
}
static void run(IR::AbstractSyntaxList nodes) {
    IR::Program p; p.syntax_list=nodes; SharedMemoryBarrierPass(p,{},{});
}
int main(){
    { IR::Block a,m,b;
      run({n(T::Block,&a),n(T::If,&m,true),n(T::Return),n(T::EndIf,&m),n(T::Block,&m),n(T::Block,&b)});
      assert(a.body==1 && m.head==0 && m.body==0 && b.body==0); }
    { IR::Block a,m,b;
      run({n(T::Block,&a),n(T::If,&m,false),n(T::Return),n(T::EndIf,&m),n(T::Block,&m),n(T::Block,&b)});
      assert(a.body==1 && m.head==0 && m.body==1 && b.body==1); }
    { IR::Block a,m,b;
      run({n(T::Block,&a),n(T::If,&m,true),n(T::EndIf,&m),n(T::Block,&m),n(T::Block,&b)});
      assert(a.body==1 && m.head==1 && m.body==1 && b.body==1); }
    { IR::Block a,m,inner,b;
      run({n(T::Block,&a),n(T::If,&m,true),n(T::If,&inner,false),n(T::Return),n(T::EndIf,&inner),n(T::Block,&inner),n(T::EndIf,&m),n(T::Block,&m),n(T::Block,&b)});
      assert(a.body==1 && m.head==0 && inner.body==0 && m.body==0 && b.body==0); }
    { IR::Block a,header,m,b;
      run({n(T::Block,&a),n(T::Loop,&m),n(T::Block,&header),n(T::Return),n(T::Repeat,&m,true),n(T::Block,&m),n(T::Block,&b)});
      assert(a.body==1 && header.body==0 && m.head==0 && m.body==0 && b.body==0); }
    { IR::Block a,header,m,b;
      run({n(T::Block,&a),n(T::Loop,&m),n(T::Block,&header),n(T::Repeat,&m,false),n(T::Block,&m),n(T::Block,&b)});
      assert(a.body==1 && header.body==1 && m.body==1 && b.body==1); }
    { IR::Block a,header,m,b;
      run({n(T::Block,&a),n(T::Loop,&m),n(T::Block,&header),n(T::Repeat,&m,true),n(T::Block,&m),n(T::Block,&b)});
      assert(a.body==1 && header.body==0 && m.head==1 && m.body==1 && b.body==1); }
    { IR::Block a,header,m,b;
      run({n(T::Block,&a),n(T::Loop,&m),n(T::Block,&header),n(T::Return),n(T::Repeat,&m,false),n(T::Block,&m),n(T::Block,&b)});
      assert(a.body==1 && header.body==0 && m.head==0 && m.body==0 && b.body==0); }
}
''')
        subprocess.run([os.environ.get('CXX','c++'), '-std=c++20', str(c), '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True, cwd=tmp)
    print('PASS: LDS barriers before/after partial returns, nested scopes, uniform branches and loops')

if __name__ == '__main__':
    src = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parents[1]/'gpu/shadps4/shader_recompiler/ir/passes/shared_memory_barrier_pass.cpp'
    os.environ.pop('BB_LDS_TAIL_IF', None)
    test_partial_returns(src.read_text())
