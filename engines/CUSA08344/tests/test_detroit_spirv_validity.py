#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Two emitter defects found by translating the game's own shaders offline and running spirv-val:
S_MEMTIME without a subgroup clock emitted a one-word constant of a 64-bit type (6 pixel shaders),
and vertex shaders using the lane id decorated an input Flat (1 vertex shader)."""
from pathlib import Path
import re
src = Path(__file__).resolve().parents[1] / 'gpu/shadps4/shader_recompiler/backend/spirv'
for path in src.glob('*.cpp'):
    text = path.read_text()
    for value in re.findall(r'Constant\((?:ctx\.)?U64, (\d+)([uUlL]*)\)', text):
        assert value[1].upper() == 'ULL', (path.name, value)
special = (src / 'emit_spirv_special.cpp').read_text()
assert 'return ctx.Constant(ctx.U64, u64{1});' in special
context = (src / 'spirv_emit_context.cpp').read_text()
for name in ('subgroup_local_invocation_id', 'subgroup_lt_mask'):
    at = context.index(f'Decorate({name}, spv::Decoration::Flat);')
    assert 'if (sw_stage == SwStage::Fragment) {' in context[at - 60:at], name
print('PASS: 64-bit constants and Flat decorations')
