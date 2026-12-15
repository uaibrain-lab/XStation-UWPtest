# SPDX-License-Identifier: GPL-2.0-or-later
"""Dozen 64-bit buffer atomics: Detroit-only overrides, caps gating and DXIL overloads.

Static checks only. Proof that the DXIL is valid needs the DXIL job or the console."""
from pathlib import Path
import hashlib, json, re, sys
root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
mesa = root / 'graphics/mesa'
common = mesa / 'common/src/microsoft'
det = mesa / 'titles/CUSA08344/src/microsoft'

# Other titles keep the shared files unchanged.
assert '{"dx.op.atomicBinOp", "O", "i@iiiii"' in (common / 'compiler/dxil_function.c').read_text()
assert '.shaderBufferInt64Atomics           = false,' in (common / 'vulkan/dzn_device.c').read_text()
assert 'options11' not in (common / 'vulkan/dzn_private.h').read_text()

fn = (det / 'compiler/dxil_function.c').read_text()
assert '{"dx.op.atomicBinOp", "O", "i@iiiiO", DXIL_ATTR_KIND_NONE},' in fn
assert '{"dx.op.atomicCompareExchange", "O", "i@iiiOO", DXIL_ATTR_KIND_NONE},' in fn

ntd = (det / 'compiler/nir_to_dxil.c').read_text()
ok = ntd[ntd.index('atomic_overload_ok(struct ntd_context *ctx, unsigned bit_size)'):]
ok = ok[:ok.index('\n}\n')]
assert 'ctx->mod.minor_version < 6' in ok and 'int64_ops = true' in ok and 'uav_int64_atomics = true' in ok
for name in ('emit_atomic_binop', 'emit_atomic_cmpxchg'):
    body = ntd[ntd.index(f'\n{name}(struct ntd_context *ctx'):]
    body = body[:body.index('\n}\n')]
    assert 'unsigned bit_size' in body and 'atomic_overload_ok(ctx, bit_size)' in body
    assert 'bit_size == 64 ? DXIL_I64 : DXIL_I32' in body
# Every call passes a width; image atomics also mark typed 64-bit use.
calls = re.findall(r'emit_atomic_(?:binop|cmpxchg)\(ctx, [^;]*\);', ntd)
assert len(calls) == 4 and all('bit_size' in c for c in calls), calls
assert ntd.count('ctx->mod.feats.atomic_int64_typed = true;') == 2
# PSV0 flags the buffers 64-bit atomics use (dxv rejects a module/PSV mismatch).
assert ntd.count('mark_atomic64_uav(ctx, handle);') == 2
assert 'util_dynarray_append(&ctx->uav_handle_resources, entry);' in ntd
assert 'ctx->last_dynamic_resource = i;' in ntd
assert 'XSTATION_DXIL_DEBUG' not in ntd
assert 'res->resource_flags |= XSTATION_PSV_RESOURCE_FLAG_USED_BY_ATOMIC64;' in ntd
heap = ntd.index('if (ctx->uav_int64_atomics && ctx->mod.feats.resource_descriptor_heap_indexing)')
assert heap < ntd.index('return emit_metadata(ctx) &&')
assert ntd.index('if (!emit_function(ctx, func, impl))') < heap

dev = (det / 'vulkan/dzn_device.c').read_text()
gate = dev[dev.index('dzn_physical_device_supports_buffer_int64_atomics(const'):]
gate = gate[:gate.index('\n}\n')]
for need in ('DXIL_VALIDATOR_1_6', 'D3D_SHADER_MODEL_6_6', 'Int64ShaderOps', 'AtomicInt64OnDescriptorHeapResourceSupported'):
    assert need in gate, need
assert '.shaderBufferInt64Atomics           = dzn_physical_device_supports_buffer_int64_atomics(pdev),' in dev
assert '.shaderSharedInt64Atomics           = false,' in dev
for opt in ('OPTIONS9', 'OPTIONS11'):
    assert f'D3D12_FEATURE_D3D12_{opt}, &pdev->{opt.lower()}' in dev
    assert f'memset(&pdev->{opt.lower()}, 0' in dev
assert 'dzn: caps SM=' in dev
priv = (det / 'vulkan/dzn_private.h').read_text()
assert 'D3D12_FEATURE_DATA_D3D12_OPTIONS9 options9;' in priv
assert 'D3D12_FEATURE_DATA_D3D12_OPTIONS11 options11;' in priv

# Manifest records the Detroit overrides by content.
manifest = {e['file']: e['sha256'] for e in json.loads((mesa / 'source-overrides.json').read_text())['CUSA08344']}
for rel in ('compiler/dxil_function.c', 'compiler/nir_to_dxil.c', 'vulkan/dzn_device.c'):
    assert manifest[Path(rel).name] == hashlib.sha256((det / rel).read_bytes()).hexdigest(), rel
print('PASS: Detroit-only Dozen int64 buffer atomics (overloads, flags, caps gate, manifest)')
