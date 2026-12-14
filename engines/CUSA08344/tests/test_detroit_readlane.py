# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile actual lane-chain and eligibility routines against a minimal SSA graph."""
from pathlib import Path
import os, subprocess, tempfile
gpu=Path(__file__).resolve().parents[1]/'gpu/shadps4'
s=(gpu/'shader_recompiler/ir/passes/readlane_elimination_pass.cpp').read_text()
helpers=s[s.index('static IR::Inst* SearchChain'):s.index('using PhiMap')]
assert 'SearchChain(inst.Arg(0).TryInst(), lane)' in s
assert 'if (!prod) continue;' in s
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp);c=p/'test.cpp';exe=p/'test'
    c.write_text(r'''
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <queue>
#include <vector>
using u32=uint32_t;
namespace boost::container {template<class T,int N>using small_vector=std::vector<T>;}
namespace IR {
enum class Opcode {WriteLane,ReadLane,Phi,UndefU32,Other};
struct Inst;
struct Value {
    Inst* ptr{};u32 imm{};
    bool IsImmediate() const{return !ptr;}
    u32 U32() const{assert(!ptr);return imm;}
    Inst* TryInst() const{return ptr;}
    Inst* InstPtr() const{assert(ptr);return ptr;}
};
struct Inst {
    Opcode op;std::vector<Value> args;
    Opcode GetOpcode() const{return op;}
    Value Arg(size_t i) const{return args.at(i);}
    size_t NumArgs() const{return args.size();}
};
}
'''+helpers.replace('arg_value.Inst()', 'arg_value.InstPtr()')+r'''
int main(){
    using namespace IR;
    Inst undef{Opcode::UndefU32,{}}, dynamic{Opcode::Other,{}};
    Inst first{Opcode::WriteLane,{{&undef},{nullptr,77},{nullptr,3}}};
    Inst second{Opcode::WriteLane,{{&first},{nullptr,88},{nullptr,4}}};
    Inst ambiguous{Opcode::WriteLane,{{&second},{nullptr,99},{&dynamic}}};
    Inst immediate{Opcode::WriteLane,{{nullptr,12},{nullptr,99},{nullptr,4}}};
    assert(SearchChain(&second,3)==&first);
    assert(SearchChain(&second,4)==&second);
    assert(SearchChain(&ambiguous,3)==nullptr);
    assert(SearchChain(&immediate,3)==nullptr);
    assert(SearchChain(&immediate,4)==&immediate);
    assert(SearchChain(nullptr,3)==nullptr);
    Inst phi{Opcode::Phi,{{&second},{&first}}};
    assert(IsPossibleToEliminate(&phi,3));
    Inst bad_phi{Opcode::Phi,{{&second},{&ambiguous}}};
    assert(!IsPossibleToEliminate(&bad_phi,3));
    Inst read{Opcode::ReadLane,{{&first},{nullptr,3}}};
    Inst nested{Opcode::Phi,{{&read},{&first}}};
    assert(!IsPossibleToEliminate(&nested,3));
    Inst cycle{Opcode::Phi,{}};
    cycle.args={{&cycle},{&first}};
    assert(IsPossibleToEliminate(&cycle,3));
}
''')
    subprocess.run([os.environ.get('CXX','c++'),'-std=c++20',str(c),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
print('PASS: lane-chain alias rejection, immediate VGPR, supported phi and nested ReadLane rejection')
