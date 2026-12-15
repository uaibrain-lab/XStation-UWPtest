# SPDX-License-Identifier: GPL-2.0-or-later
"""64-bit MUBUF atomics must translate (not fall to LogMissingOpcode) and honour GCN register layout."""
from pathlib import Path
import re, sys
root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
gpu = root / 'gpu/shadps4'
vm = (gpu / 'shader_recompiler/frontend/translate/vector_memory.cpp').read_text()
ser = (gpu / 'video_core/renderer_vulkan/vk_pipeline_serialization.cpp').read_text()

for name, op in [('ADD', 'Add'), ('SUB', 'Sub'), ('AND', 'And'), ('OR', 'Or'),
                 ('XOR', 'Xor'), ('CMPSWAP', 'CmpSwap')]:
    assert re.search(rf'case Opcode::BUFFER_ATOMIC_{name}_X2:\s*return BUFFER_ATOMIC<IR::U64>\(AtomicOp::{op}, inst\);', vm), name
assert re.search(r'case Opcode::BUFFER_ATOMIC_SUB:\s*return BUFFER_ATOMIC\(AtomicOp::Sub, inst\);', vm)
assert 'ISub(handle, address, vdata_val, buffer_info)' in vm.replace('BufferAtomic', '')

body = vm[vm.index('void Translator::BUFFER_ATOMIC(AtomicOp op'):vm.index('// Image Memory')]
# CMPSWAP_X2: new = vdata[0..1], compare = vdata[2..3]
assert 'GetVectorReg<Shader::IR::U32>(vdata + 2)' in body and 'GetVectorReg<Shader::IR::U32>(vdata + 3)' in body
# GLC return of a 64-bit op writes both result words, never aborts
glc = body[body.index('if (mubuf.glc)'):]
assert 'UNREACHABLE' not in glc
assert 'SetVectorReg(vdata, ' in glc and 'SetVectorReg(vdata + 1, ' in glc
assert 'CompositeExtract(words, 0)' in glc and 'CompositeExtract(words, 1)' in glc
# Not translated on purpose: no 64-bit IR exists for these, they must stay rejected.
for name in ('SWAP', 'INC', 'DEC'):
    assert f'BUFFER_ATOMIC_{name}_X2' not in vm
# Cached SPIR-V from before this change must not be reused.
assert int(re.search(r'ShaderBinaryVersion = (\d+)u;', ser).group(1)) >= 76
print('PASS: buffer atomic X2 translation, CMPSWAP register layout, GLC return, cache version')
