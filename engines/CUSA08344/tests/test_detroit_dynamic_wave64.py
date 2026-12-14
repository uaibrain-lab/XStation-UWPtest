# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the actual wave64 ReadLane lowering with a scalar IR interpreter.
The shared scratch simulates other invocations' writes; this is not a GPU test.
"""
from pathlib import Path
import os, subprocess, tempfile, re
gpu=Path(__file__).resolve().parents[1]/'gpu/shadps4'
s=(gpu/'shader_recompiler/ir/passes/lower_wave64_pass.cpp').read_text()
selection=s[s.index('const auto uniform_blocks = FindUniformBlocks'):s.index('// God of War port (2026-11-03): an InverseBallot')]
assert re.search(r'if \(inst.GetOpcode\(\) == IR::Opcode::ReadLane\)\s*\{[^}]*push_worklist\(inst\);',selection)
assert 'if (is_uniform)' in selection
assert 'ReadLane && inst.Arg(1).IsImmediate()' not in selection
scratch=s[s.index('        const auto scratch_at ='):s.index('        if (inst->GetOpcode() == IR::Opcode::Ballot)',s.index('        const auto scratch_at ='))]
begin=s.index('} else if (inst->GetOpcode() == IR::Opcode::ReadLane) {')
body=s[begin+len('} else if (inst->GetOpcode() == IR::Opcode::ReadLane) {'):s.index('} else if (inst->GetOpcode() == IR::Opcode::InverseBallot)',begin)]
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp);c=p/'test.cpp';exe=p/'test'
    c.write_text(r'''
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <vector>
using u32=uint32_t;
namespace IR {using U32=u32;}
struct Inst {
    u32 value, lane, result=0;
    u32 Arg(int i) const{return i==0?value:lane;}
    void ReplaceUsesWithAndRemove(u32 v){result=v;}
};
struct Emitter {
    std::vector<u32> words;
    u32 base, barriers=0, writes=0, loads=0;
    u32 Imm32(u32 x){return x;}
    u32 IAdd(u32 a,u32 b){return a+b;}
    u32 ShiftLeftLogical(u32 a,u32 b){return a<<b;}
    u32 BitwiseAnd(u32 a,u32 b){return a&b;}
    u32 UMin(u32 a,u32 b){return std::min(a,b);}
    bool ILessThan(u32 a,u32 b,bool){return a<b;}
    u32 Select(bool b,u32 t,u32 f){return b?t:f;}
    u32 LoadShared(int bits,bool,u32 off){
        assert(bits==32 && barriers==1 && off>=base && (off-base)%4==0);
        ++loads;return words.at((off-base)/4);
    }
    void WriteShared(int bits,u32 value,u32 off){
        assert(bits==32 && barriers==0 && off>=base && (off-base)%4==0);
        words.at((off-base)/4)=value;++writes;
    }
    void Barrier(){++barriers;}
};
static void check(u32 num_threads,u32 invocation_index,u32 target) {
    const u32 scratch_base=128, wave_base=invocation_index&~63u;
    Emitter ir{std::vector<u32>(num_threads),scratch_base};
    for(u32 i=0;i<num_threads;++i) ir.words[i]=1000+i;
    Inst op{1000+invocation_index,target}; Inst* inst=&op;
'''+scratch+body+r'''
    const u32 index=wave_base+(target&63u);
    assert(op.result==(index<num_threads?1000+index:0));
    assert(ir.writes==1 && ir.loads==1 && ir.barriers==2);
}
int main(){
    for(u32 n:{33u,48u,64u,65u,96u,128u,129u}){
        for(u32 i=0;i<n;++i)
            for(u32 lane:{0u,1u,31u,32u,47u,63u,64u,95u,127u,0xffffffffu})
                check(n,i,lane);
    }
}
''')
    subprocess.run([os.environ.get('CXX','c++'),'-std=c++17',str(c),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
print('PASS: dynamic wave64 ReadLane selection, both halves, partial waves, masking and barriers')

def test_mask_provenance(source):
    start = source.index('        const auto classify = [&](const IR::Value& root')
    end = source.index('        u32 lowered_count', start) if '        u32 lowered_count' in source else len(source)
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        c, exe = p / 'mask.cpp', p / 'mask'
        c.write_text(r'''
#include <cassert>
#include <cstddef>
#include <deque>
#include <set>
#include <vector>
namespace IR {
enum class Opcode {Ballot, GetAttributeU32, BitwiseAnd32, BitwiseOr32,
    BitwiseXor32, BitwiseNot32, SelectU32, BitwiseAnd64, BitwiseOr64,
    BitwiseXor64, BitwiseNot64, SelectU64, PackUint2x32, UnpackUint2x32,
    CompositeConstructU32x2, CompositeExtractU32x2, Phi, Other};
struct Inst;
struct Value {
    const Inst* ptr{};
    const Inst* TryInst() const { return ptr; }
};
struct Inst {
    Opcode op;
    std::vector<Value> args;
    Opcode GetOpcode() const { return op; }
    size_t NumArgs() const { return args.size(); }
    Value Arg(size_t i) const { return args.at(i); }
};
}
int main() {
    using O = IR::Opcode;
    const IR::Inst wide{O::Ballot, {}}, narrow{O::Ballot, {}};
    const std::set<const IR::Inst*> lowered_ballots{&wide};
''' + source[start:end] + r'''
    auto check = [&](const IR::Inst* root, bool want_wide, bool want_narrow) {
        bool wide_seen = false, narrow_seen = false;
        classify({root}, wide_seen, narrow_seen);
        assert(wide_seen == want_wide && narrow_seen == want_narrow);
    };
    check(&wide, true, false);
    check(&narrow, false, true);
    const IR::Inst mixed{O::BitwiseOr64, {{&wide}, {&narrow}}};
    check(&mixed, true, true);
    std::deque<IR::Inst> chain;
    const IR::Inst* deep = &narrow;
    for (int i=0; i<80; ++i) {
        chain.push_back({O::BitwiseNot64, {{deep}}});
        deep = &chain.back();
    }
    const IR::Inst deep_mixed{O::BitwiseOr64, {{deep}, {&wide}}};
    check(&deep_mixed, true, true);
    check(deep, false, true);
    const IR::Inst* deep_wide = &wide;
    for (int i=0; i<80; ++i) {
        chain.push_back({O::BitwiseNot64, {{deep_wide}}});
        deep_wide = &chain.back();
    }
    check(deep_wide, true, false);
    IR::Inst cyclic{O::Phi, {}};
    cyclic.args = {{&cyclic}, {&wide}, {deep}};
    check(&cyclic, true, true);
    const IR::Inst neutral{O::Other, {}};
    check(&neutral, false, false);
}
''')
        subprocess.run([os.environ.get('CXX','c++'), '-std=c++20', str(c), '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    print('PASS: native/wide/mixed mask provenance, deep graphs and cyclic Phi')

test_mask_provenance(s)

def test_scratch_budget(source):
    start = source.index('    const u32 scratch_base = Common::AlignUp')
    marker = '    // God of War port (2026-11-03): an InverseBallot'
    end = source.index(marker, start) if marker in source[start:] else len(source)
    budget = source[start:end].replace('return;', 'return false;')
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        c, exe = p / 'budget.cpp', p / 'budget'
        c.write_text(r'''
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <vector>
using u32=uint32_t; using u64=uint64_t;
namespace IR {
enum class Opcode {Ballot,ReadLane,ReadFirstLane,InverseBallot,GetAttributeU32};
struct Inst {Opcode op; Opcode GetOpcode() const {return op;}};
}
namespace Common { constexpr u32 AlignUp(u32 n,size_t a){return (n+a-1)/a*a;} }
struct Info {u32 shared_memory_scratch_size=0;};
struct Program {Info info;};
struct RuntimeInfo {struct {struct {u32 shared_memory_size;} cs;} hw;};
struct Profile {u32 max_shared_memory_size;};
#define LOG_WARNING(...) ((void)0)
static bool run(std::vector<IR::Inst*>& worklist, u32 num_threads,
                RuntimeInfo runtime_info, Profile profile, Program& program) {
''' + budget + r'''
    return !worklist.empty();
}
int main(){
    using O=IR::Opcode;
    IR::Inst mask{O::InverseBallot},lt{O::GetAttributeU32},ballot{O::Ballot},
             lane{O::ReadLane},first{O::ReadFirstLane};
    auto check=[&](std::vector<IR::Inst*> w,u32 used,u32 cap,
                   std::vector<IR::Inst*> expected,u32 scratch){
        Program p;
        assert(run(w,64,{{{used}}},{cap},p)==!expected.empty());
        assert(w==expected);
        assert(p.info.shared_memory_scratch_size==scratch);
    };
    check({&mask},32768,32768,{&mask},0);
    check({&lt},32768,32768,{&lt},0);
    check({&mask,&lt},32767,32768,{&mask,&lt},0);
    check({&mask,&ballot},32768,32768,{&mask},0);
    check({&ballot},32768,32768,{},0);
    check({&lane},32512,32768,{&lane},256);
    check({&first},32513,32768,{},0);
    check({&mask,&ballot},32511,32768,{&mask,&ballot},257);
    check({&mask,&lane},32768,32768,{&mask},0);
    check({&ballot,&lt,&lane,&mask,&first},32768,32768,{&lt,&mask},0);
    check({&ballot,&lt,&lane,&mask,&first},0,32768,{&ballot,&lt,&lane,&mask,&first},256);
}
''')
        subprocess.run([os.environ.get('CXX','c++'), '-std=c++20', str(c), '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True, cwd=tmp)
    if marker in source:
        assert source.index('std::erase_if(worklist, needs_scratch)') < source.index('std::set<const IR::Inst*> lowered_ballots')
    print('PASS: Wave64 scratch budget, retained arithmetic, rejected LDS, and provenance order')

test_scratch_budget(s)

def test_uniform_blocks(source):
    start = source.index('static std::vector<IR::Block*> FindUniformBlocks(')
    end = source.index('void LowerWave64BallotPass(', start) if 'void LowerWave64BallotPass(' in source else len(source)
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        c, exe = p / 'uniform.cpp', p / 'uniform'
        c.write_text(r'''
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <vector>
using u32 = uint32_t;
#define ASSERT(x) assert(x)
namespace IR {
struct Block {};
struct AbstractSyntaxNode {
    enum class Type {Block, If, EndIf, Loop, Repeat, Break, Return, Unreachable};
    struct Data {
        Block* block{};
        struct {bool cond{}; Block* merge{};} if_node, repeat;
        struct {Block* merge{};} end_if, loop;
    } data{};
    Type type{};
};
struct Program {std::vector<AbstractSyntaxNode> syntax_list;};
}
static bool IsWorkgroupDivergent(bool cond) {return cond;}
''' + source[start:end] + r'''
using Type = IR::AbstractSyntaxNode::Type;
static IR::AbstractSyntaxNode n(Type type, IR::Block* block = nullptr, bool divergent = false) {
    IR::AbstractSyntaxNode node{};
    node.type = type;
    node.data.block = block;
    node.data.if_node = {divergent, block};
    node.data.repeat = {divergent, block};
    node.data.end_if.merge = block;
    node.data.loop.merge = block;
    return node;
}
int main() {
    IR::Block a, b, merge, inner;
    auto check = [&](std::vector<IR::AbstractSyntaxNode> nodes, std::vector<IR::Block*> expected) {
        assert(FindUniformBlocks({nodes}) == expected);
    };
    const auto first = n(Type::Block, &a), last = n(Type::Block, &b);
    const auto ret = n(Type::Return), end = n(Type::EndIf, &merge);
    check({first, n(Type::If,&merge,true), ret,end,last}, {&a});
    check({first, n(Type::If,&merge,false), ret,end,last}, {&a,&b});
    check({first, n(Type::If,&merge,true), end,last}, {&a,&b});
    check({first, n(Type::If,&merge,true), n(Type::If,&inner,false), ret,
           n(Type::EndIf,&inner),end,last}, {&a});
    check({first, n(Type::Loop,&merge), ret,n(Type::Repeat,&merge),last}, {&a});
    check({first, n(Type::Loop,&merge),n(Type::Repeat,&merge),last}, {&a,&b});
    check({first,last,ret}, {&a,&b});
}
''')
        subprocess.run([os.environ.get('CXX','c++'), '-std=c++20', str(c), '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    print('PASS: Wave64 uniform blocks after conditional exits, nested scopes and loops')

test_uniform_blocks(s)
