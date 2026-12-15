# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile the shared-to-storage index emitted for each access width."""
import os
from pathlib import Path
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
s = (root / 'gpu/shadps4/shader_recompiler/ir/passes/shared_memory_to_storage_pass.cpp').read_text()
helper = re.search(r'static IR::Type SharedAccessType\(.*?^}', s, re.M | re.S)
index = re.search(r'const IR::U32 address\s*=\s*(.+?);', s, re.S).group(1)
ops = sorted(set(re.findall(r'case IR::Opcode::(\w+)', s))) + ['Unrelated']
head = '#include <cassert>\n#include <cstdint>\nusing u32=uint32_t;\nnamespace IR { using U32=u32; enum class Type{Void,U16,U32,U64}; enum class Opcode{' + ','.join(ops) + '}; struct Inst {Opcode op; u32 byte; Opcode GetOpcode()const{return op;} u32 Arg(int i)const{assert(i==0);return byte;} }; }\n'
mock = '''struct Emitter {
u32 IAdd(u32 a,u32 b){return a+b;}
u32 Imm32(u32 a){return a;}
u32 ShiftRightLogical(u32 a,u32 b){return a>>b;}
};
'''
helper_code = helper.group(0) if helper else 'static IR::Type SharedAccessType(const IR::Inst&){return IR::Type::Void;}'
# Run the exact address expression along with its width-specific setup.
byte_setup = re.search(r'const IR::U32 byte_address\s*=\s*.+?;', s).group(0)
shift_setup = re.search(r'const u32 shift\s*=\s*.+?;', s).group(0)
# LowerSharedAccess receives the byte address after the per-workgroup offset.
prelude = byte_setup + '\nconst auto type = SharedAccessType(inst);\n' + shift_setup + '\n'
tail = '''
int main(){
  using O=IR::Opcode;
  for(u32 group:{0u,1u,7u}){
    const auto base=group*512u;
    assert(lower(O::LoadSharedU16,group,6)==(base+6)/2);
    assert(lower(O::WriteSharedU16,group,510)==(base+510)/2);
    assert(lower(O::LoadSharedU32,group,12)==(base+12)/4);
    assert(lower(O::SharedAtomicAnd32,group,508)==(base+508)/4);
    assert(lower(O::SharedAtomicOr32,group,508)==(base+508)/4);
    assert(lower(O::WriteSharedU64,group,504)==(base+504)/8);
    assert(lower(O::SharedAtomicIAdd64,group,24)==(base+24)/8);
  }
}
'''
with tempfile.TemporaryDirectory() as folder:
    p = Path(folder)
    source = p/'index.cpp'
    source.write_text('#include <initializer_list>\n'+head + mock + helper_code +
                      '\nstatic u32 lower(IR::Opcode op,u32 group,u32 byte){Emitter ir; IR::Inst inst{op,byte}; const u32 offset=group*512u;\n' +
                      prelude + 'return ' + index + ';}\n' + tail)
    exe = p/'index'
    subprocess.run([os.environ.get('CXX','c++'), '-std=c++17', str(source), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
