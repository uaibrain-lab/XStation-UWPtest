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
