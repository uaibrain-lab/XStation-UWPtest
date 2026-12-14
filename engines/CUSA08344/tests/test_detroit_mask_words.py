# SPDX-License-Identifier: GPL-2.0-or-later
"""Check provenance of masks rebuilt from 32-bit words in the real Wave64 pass."""
from pathlib import Path
import os, subprocess, sys, tempfile

path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / 'gpu/shadps4/shader_recompiler/ir/passes/lower_wave64_pass.cpp'
s = path.read_text()
start = s.index('        const auto classify = [&](const IR::Value& root')
end = s.index('        u32 lowered_count', start) if '        u32 lowered_count' in s else len(s)
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp); c = p / 'mask.cpp'; exe = p / 'mask'
    c.write_text(r'''
#include <cassert>
#include <cstddef>
#include <set>
#include <vector>
namespace IR {
enum class Opcode {Ballot, GetAttributeU32, BitwiseAnd32, BitwiseOr32,
    BitwiseXor32, BitwiseNot32, BitwiseAnd64, BitwiseOr64, BitwiseXor64,
    BitwiseNot64, SelectU32, SelectU64, PackUint2x32, UnpackUint2x32,
    CompositeConstructU32x2, CompositeExtractU32x2, Phi, Other};
struct Inst;
struct Value {const Inst* ptr{}; const Inst* TryInst() const {return ptr;}};
struct Inst {
    Opcode op; std::vector<Value> args;
    Opcode GetOpcode() const {return op;}
    size_t NumArgs() const {return args.size();}
    Value Arg(size_t i) const {return args.at(i);}
};
}
int main() {
    using O = IR::Opcode;
    IR::Inst wide{O::Ballot,{}}, native{O::Ballot,{}};
    const std::set<const IR::Inst*> lowered_ballots{&wide};
''' + s[start:end] + r'''
    auto check=[&](const IR::Inst* root,bool w,bool n){
        bool lowered=false, native_seen=false;
        classify({root},lowered,native_seen);
        assert(lowered==w && native_seen==n);
    };
    IR::Inst w_unpack{O::UnpackUint2x32,{{&wide}}}, n_unpack{O::UnpackUint2x32,{{&native}}};
    IR::Inst w_word{O::CompositeExtractU32x2,{{&w_unpack},{}}}, n_word{O::CompositeExtractU32x2,{{&n_unpack},{}}};
    for(auto op:{O::BitwiseAnd32,O::BitwiseOr32,O::BitwiseXor32}) {
        IR::Inst word{op,{{&n_word},{}}};
        IR::Inst pair{O::CompositeConstructU32x2,{{&word},{&w_word}}};
        IR::Inst mask{O::PackUint2x32,{{&pair}}};
        check(&mask,true,true);
    }
    IR::Inst neg{O::BitwiseNot32,{{&w_word}}};
    check(&neg,true,false);
    IR::Inst select{O::SelectU32,{{},{&w_word},{&n_word}}};
    check(&select,true,true);
    IR::Inst cond{O::Phi,{{&native}}}; // synthetic control dependency, not a mask operand
    IR::Inst select64{O::SelectU64,{{&cond},{&wide},{&wide}}};
    check(&select64,true,false);
    IR::Inst select32{O::SelectU32,{{&cond},{&w_word},{&w_word}}};
    check(&select32,true,false);
    check(&n_word,false,true);
}
''')
    subprocess.run([os.environ.get('CXX','c++'),'-std=c++20',str(c),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True,cwd=tmp)
print('PASS: split-word bitwise masks, mixed provenance and select operands')
