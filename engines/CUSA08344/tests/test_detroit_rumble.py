# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile actual host gate and runtime publication helper; no full UWP build."""
from pathlib import Path
import os, subprocess, tempfile
root=Path(__file__).resolve().parents[3]
src=(root/'engines/CUSA08344/src/runtime_pad.c').read_text()
start=src.index('static _Atomic(uint32_t) detroit_rumble;')
end=src.index('#ifdef _WIN32',start)
c= '#include <stdint.h>\n#include <stdatomic.h>\n#include <assert.h>\n'+src[start:end]+r'''
int main(void){
    detroit_rumble_set(10,200);assert(atomic_load(&detroit_rumble)==0x0001c80au);
    detroit_rumble_set(10,200);assert(atomic_load(&detroit_rumble)==0x0002c80au);
    detroit_rumble_set(0,0);assert(atomic_load(&detroit_rumble)==0x00030000u);
    atomic_store(&detroit_rumble,0xffff0000u);
    detroit_rumble_set(255,128);assert(atomic_load(&detroit_rumble)==0x000080ffu);
}
'''
cpp=r'''
#include "detroit_rumble.h"
#include <cassert>
int main(){
    DetroitRumbleGate g;
    auto r=g.update(0,false,true);assert(r.apply&&!r.small_motor&&!r.large_motor);
    r=g.update(0x1c80a,true,false);assert(r.apply&&r.small_motor==10&&r.large_motor==200);
    assert(!g.update(0x1c80a,true,false).apply);
    r=g.update(0x2c80a,false,false);assert(r.apply&&!r.small_motor&&!r.large_motor);
    assert(!g.update(0x2c80a,true,false).apply);
    r=g.update(0x3ff01,true,true);assert(r.apply&&!r.small_motor&&!r.large_motor);
    assert(!g.update(0x3ff01,true,false).apply);
    r=g.update(0x4ff01,true,false);assert(r.apply&&r.small_motor==1&&r.large_motor==255);
    r=g.update(0x50000,true,false);assert(r.apply&&!r.small_motor&&!r.large_motor);
}
'''
# -Dsmall=char: the Windows SDK's rpcndr.h defines small as a macro; the host must compile with it.
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp)
    for name,code,compiler,flags in [('pub.c',c,os.environ.get('CC','cc'),['-std=c11']),('gate.cpp',cpp,os.environ.get('CXX','c++'),['-std=c++17','-Dsmall=char','-I',str(root/'source')])]:
        file=p/name;file.write_text(code);exe=p/'test'
        subprocess.run([compiler,*flags,str(file),'-o',str(exe)],check=True)
        subprocess.run([str(exe)],check=True)
print('PASS: rumble publication, repeated commands, motor mapping, focus and controller replacement')
