# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile the actual halfword lowering and interleave its emitted memory operations."""
from pathlib import Path
import os, subprocess, sys, tempfile
path = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parents[1]/'gpu/shadps4/shader_recompiler/ir/passes/shared_memory_simplify_pass.cpp'
s = path.read_text()
start = s.index('                case IR::Opcode::LoadSharedU16: {')
end = s.index('                default:', start) if '                default:' in s[start:] else len(s)
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp); c=p/'half.cpp'; exe=p/'half'
    c.write_text(r'''
#include <cassert>
#include <cstdint>
#include <functional>
#include <memory>
#include <vector>
using u32=uint32_t;
namespace IR {
using U32=std::function<u32()>;
using U16=U32;
enum class Opcode {LoadSharedU16, WriteSharedU16};
}
struct Memory {u32 word;};
struct Emitter {
    Memory& memory;
    std::vector<std::function<void()>> steps;
    unsigned atomic_ops=0, ordinary_ops=0;
    std::vector<bool> flags;
    IR::U32 Imm32(u32 v){return [v]{return v;};}
    IR::U32 BitwiseAnd(IR::U32 a,IR::U32 b){return [=]{return a()&b();};}
    IR::U32 BitwiseNot(IR::U32 a){return [=]{return ~a();};}
    IR::U32 IMul(IR::U32 a,IR::U32 b){return [=]{return a()*b();};}
    IR::U32 UConvert(int bits,IR::U32 a){return [=]{return bits==16?a()&0xffffu:a();};}
    IR::U32 BitFieldExtract(IR::U32 a,IR::U32 off,IR::U32 bits){return [=]{assert(bits()==16);return (a()>>off())&0xffffu;};}
    IR::U32 BitFieldInsert(IR::U32 a,IR::U32 b,IR::U32 off,IR::U32 bits){return [=]{assert(bits()==16);return (a()&~(0xffffu<<off()))|((b()&0xffffu)<<off());};}
    IR::U32 LoadShared(int bits,bool,IR::U32 off){
        ++ordinary_ops; auto v=std::make_shared<u32>();
        steps.push_back([this,off,v,bits]{assert(bits==32&&off()==4);*v=memory.word;});return [v]{return *v;};
    }
    void WriteShared(int bits,IR::U32 v,IR::U32 off){
        ++ordinary_ops;steps.push_back([this,bits,v,off]{assert(bits==32&&off()==4);memory.word=v();});
    }
    IR::U32 Atomic(IR::U32 off,IR::U32 data,bool gds,bool is_or){
        ++atomic_ops;flags.push_back(gds);auto old=std::make_shared<u32>();
        steps.push_back([this,off,data,old,is_or]{assert(off()==4);*old=memory.word;memory.word=is_or?memory.word|data():memory.word&data();});return [old]{return *old;};
    }
    IR::U32 SharedAtomicAnd(IR::U32 off,IR::U32 v,bool gds){return Atomic(off,v,gds,false);}
    IR::U32 SharedAtomicOr(IR::U32 off,IR::U32 v,bool gds){return Atomic(off,v,gds,true);}
};
struct Inst {
    IR::Opcode op;u32 value;bool gds;IR::U32 result;bool invalid=false;
    auto GetOpcode()const{return op;}
    IR::U32 Arg(int i)const{assert(i==1);return [v=value]{return v;};}
    template<class T>T Flags()const{return gds;}
    void ReplaceUsesWithAndRemove(IR::U32 v){result=v;invalid=true;}
    void Invalidate(){invalid=true;}
};
static void lower(Emitter& ir,Inst& inst,u32 byte_offset){
    const IR::U32 offset=ir.Imm32(byte_offset);
    for(int once=0;once<1;++once){switch(inst.GetOpcode()){
''' + s[start:end] + r'''
    }}
    assert(inst.invalid);
}
int main(){
    using O=IR::Opcode;
    // Enumerate all six legal schedules of two two-step writes.
    for(u32 initial:{0u,0xffffffffu,0x12345678u}){
        for(unsigned schedule=0;schedule<16;++schedule){
            if(__builtin_popcount(schedule)!=2)continue;
            Memory m{initial};Emitter low{m},high{m};
            Inst a{O::WriteSharedU16,0xa55au,false},b{O::WriteSharedU16,0x5aa5u,false};
            lower(low,a,4);lower(high,b,6);
            assert(low.steps.size()==2&&high.steps.size()==2);
            unsigned i=0,j=0;
            for(unsigned step=0;step<4;++step){if(schedule&(1u<<step))low.steps[i++]();else high.steps[j++]();}
            assert(m.word==0x5aa5a55au);
        }
    }
    // Reads of an untouched half are stable even between atomic updates of its neighbor.
    for(unsigned read_at=0;read_at<=2;++read_at){
        Memory m{0x12345678u};Emitter write{m},read{m};
        Inst w{O::WriteSharedU16,0xfedcu,true},r{O::LoadSharedU16,0,true};
        lower(write,w,6);lower(read,r,4);
        for(unsigned k=0;k<=2;++k){if(k==read_at)read.steps[0]();if(k<2)write.steps[k]();}
        assert(r.result()==0x5678u&&m.word==0xfedc5678u);
        assert(read.atomic_ops==1&&read.ordinary_ops==0);
        assert(write.flags==std::vector<bool>({true,true})&&read.flags==std::vector<bool>({true}));
    }
}
''')
    subprocess.run([os.environ.get('CXX','c++'),'-std=c++17',str(c),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True,cwd=tmp)
print('PASS: all six independent-half write schedules over three initial words, adjacent read interleavings, GDS flags')
