# SPDX-License-Identifier: GPL-2.0-or-later
"""Emit compute modules with Detroit's production buffer emitters and vendored Sirit."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

gpu = Path(__file__).resolve().parents[1] / 'gpu'
sirit = gpu / 'third_party/sirit'
backend = Path(sys.argv[1]) if len(sys.argv) > 1 else gpu / 'shadps4/shader_recompiler/backend/spirv'


def section(file, start, end):
    src = (backend / (file + '.cpp')).read_text()
    i = src.index(start)
    return src[i:src.index(end, i)]


ctx = 'spirv_emit_context'
ops = 'emit_spirv_context_get_set'
atomic = 'emit_spirv_atomic'
conv = 'emit_spirv_convert'
loads = 'Id EmitLoadBufferU8('
if 'static std::pair<Id, Id> PackedBufferAddress' in (backend / (ops + '.cpp')).read_text():
    loads = 'static std::pair<Id, Id> PackedBufferAddress'
code = r"""
#include <algorithm>
#include <cassert>
#include <fstream>
#include <sirit/sirit.h>
using Sirit::Id;
using u32 = uint32_t;
namespace IR { struct Inst {}; enum Type { U8=1, U16=2, U32=4, F32=8, U64=16 }; }
bool True(int v) { return v != 0; }
enum class PointerType { U8, U16, U32, F32, U64 };
enum class PointerSize { B8, B16, B64 };
enum class BufferType { Guest, SharedMemory };
namespace Shader { enum class SwStage { Compute, TessellationControl }; }
struct Buffer {
    std::pair<Id,Id> aliases[5]{};
    Id offsets[3]{};
    auto& Alias(PointerType t) const { return aliases[int(t)]; }
    auto& Alias(PointerType t) { return aliases[int(t)]; }
    Id Offset(PointerSize t) const { return offsets[int(t)]; }
};
struct EmitContext : Sirit::Module {
    struct { bool support_int8, support_int16, support_storage16; } profile{};
    struct Desc { bool is_written; int used_types; BufferType buffer_type; };
    struct { Desc buffers[1]; } info{};
    Buffer buffers[1];
    Shader::SwStage sw_stage = Shader::SwStage::Compute;
    Id u64_zero_value{};
    bool null = false;
    bool IsNullBuffer(u32) const { return null; }
    Id U32[2]{}, U1[2]{}, S32[2]{}, F32[2]{}, U8{}, U16{}, S16{}, U64{};
    Id u32_zero_value{}, u16_zero_value{}, u8_zero_value{};
    EmitContext() : Module(0x00010500) {}
    Id ConstU32(u32 v) { return Constant(U32[1], v); }
    std::pair<Id, Id> DefineBuffer(bool write, bool, int shift, BufferType, Id type, u32 binding = 0) {
        auto storage = spv::StorageClass::StorageBuffer;
        auto arr = TypeRuntimeArray(type);
        auto block = TypeStruct(arr);
        if (binding == 0 || buffers[0].Alias(PointerType::U32).first.value == 0) {
            Decorate(arr, spv::Decoration::ArrayStride, 1u << shift);
            Decorate(block, spv::Decoration::Block);
            MemberDecorate(block, 0u, spv::Decoration::Offset, 0u);
        }
        auto var = AddGlobalVariable(TypePointer(storage, block), storage);
        Decorate(var, spv::Decoration::Binding, u32(binding));
        Decorate(var, spv::Decoration::DescriptorSet, 0u);
        if (!write) Decorate(var, spv::Decoration::NonWritable);
        return {var, TypePointer(storage, type)};
    }
    void DefineAliases() {
        auto& spv_buffer = buffers[0];
        auto& desc = info.buffers[0];
        bool is_coherent = false;
""" + section(ctx, '        if (True(desc.used_types & IR::Type::U64)) {\n            spv_buffer',
              '        ++binding.unified;') + r"""
    }
};
""" + section(atomic, 'std::pair<Id, Id> AtomicArgs', 'Id AtomicFloatMinMax') + (
    section(atomic, 'void StorePackedBuffer', 'Id EmitSharedAtomicIAdd32')
    if loads.startswith('static') else '') + section(ops, loads, 'Id EmitLoadBufferU32(') + (
    section(ops, 'void EmitStoreBufferU8(', 'void EmitStoreBufferU32(')) + (
    section(conv, 'Id ExtractU16(', 'Id ExtractS16(')) + (
    section(conv, 'Id EmitConvertU16U32(', 'Id EmitConvertU8U32(')) + (
    section(conv, 'Id EmitConvertS32S16(', '} // namespace Shader')) + r"""
""" + section('emit_spirv_barriers', 'void EmitBarrier(', 'void EmitWorkgroupMemoryBarrier(') + (
    section(atomic, 'Id BufferAtomicPointerU64(', 'Id ImageAtomicU32(')) + ''.join(
    section(atomic, 'Id EmitBufferAtomic' + op + '64(', '\n}\n') + '\n}\n'
    for op in ['ISub', 'And', 'Or', 'Xor', 'CmpSwap']) + r"""
void check_spill(bool spilled) {
    EmitContext ctx;
    ctx.AddCapability(spv::Capability::Shader);
    ctx.AddCapability(spv::Capability::Int64);
    ctx.AddCapability(spv::Capability::Int64Atomics);
    ctx.SetMemoryModel(spv::AddressingModel::Logical, spv::MemoryModel::GLSL450);
    ctx.U32[1] = ctx.TypeUInt(32);
    ctx.U64 = ctx.TypeUInt(64);
    ctx.u32_zero_value = ctx.ConstU32(0);
    ctx.info.buffers[0] = {true, IR::U64, spilled ? BufferType::SharedMemory : BufferType::Guest};
    ctx.DefineAliases();
    auto fn = ctx.OpFunction(ctx.TypeVoid(), spv::FunctionControlMask::MaskNone,
                             ctx.TypeFunction(ctx.TypeVoid()));
    ctx.AddEntryPoint(spv::ExecutionModel::GLCompute, fn, "main",
                      ctx.buffers[0].Alias(PointerType::U64).first);
    ctx.AddExecutionMode(fn, spv::ExecutionMode::LocalSize, 1u, 1u, 1u);
    ctx.AddLabel();
    const Id x = ctx.Constant(ctx.U64, uint64_t{0x100000001});
    const Id at = ctx.ConstU32(7);
    EmitBufferAtomicISub64(ctx, nullptr, 0, at, x);
    auto literal = [&](uint64_t n) { return ctx.Constant(ctx.U64, n); };
    EmitBufferAtomicAnd64(ctx, nullptr, 0, at, literal(~uint64_t{1}));
    EmitBufferAtomicOr64(ctx, nullptr, 0, at, literal(0x400000000ull));
    EmitBufferAtomicXor64(ctx, nullptr, 0, at, literal(0x800000003ull));
    EmitBufferAtomicCmpSwap64(ctx, nullptr, 0, at, x, literal(0xc00000003ull));
    EmitBarrier(ctx);
    ctx.OpReturn();
    ctx.OpFunctionEnd();
    auto binary = ctx.Assemble();
    std::vector<u32> constants(binary[3]);
    int barriers = 0;
    for (size_t i = 5; i < binary.size(); i += binary[i] >> 16) {
        auto op = spv::Op(binary[i] & 0xffff);
        if (op == spv::Op::OpConstant) constants.at(binary[i+2]) = binary[i+3];
        if (op == spv::Op::OpControlBarrier) {
            auto mask = constants.at(binary[i+3]);
            assert(mask & u32(spv::MemorySemanticsMask::WorkgroupMemory));
            assert(bool(mask & u32(spv::MemorySemanticsMask::UniformMemory)) == spilled);
            ++barriers;
        }
    }
    assert(barriers == 1);
    std::ofstream file(spilled ? "spill.spv" : "guest.spv", std::ios::binary);
    file.write(reinterpret_cast<char*>(binary.data()), binary.size()*4);
}
void emit(int bits, int mode, bool write) {
    EmitContext ctx;
    auto& profile = ctx.profile;
    profile = {bits == 8 && mode == 2, mode != 0, mode == 2};
    ctx.AddCapability(spv::Capability::Shader);
""" + section('emit_spirv', '    if (profile.support_int8)', '    if (info.uses_fp16)') + r"""
    ctx.SetMemoryModel(spv::AddressingModel::Logical, spv::MemoryModel::GLSL450);
    Id type = ctx.U32[1] = ctx.TypeUInt(32);
    ctx.U1[1] = ctx.TypeBool();
    ctx.U8 = profile.support_int8 ? ctx.TypeUInt(8) : type;
    ctx.U16 = profile.support_int16 ? ctx.TypeUInt(16) : type;
    ctx.u32_zero_value = ctx.ConstU32(0);
    ctx.u8_zero_value = ctx.Constant(ctx.U8, 0u);
    ctx.u16_zero_value = ctx.Constant(ctx.U16, 0u);
    ctx.info.buffers[0] = {write, bits == 8 ? IR::U8 : IR::U16, BufferType::Guest};
    ctx.DefineAliases();
    auto& buf = ctx.buffers[0];
    assert(bool(buf.Alias(PointerType::U32).first.value) == (mode != 2));
    assert(bool(buf.Alias(bits == 8 ? PointerType::U8 : PointerType::U16).first.value) == (mode == 2));
    buf.offsets[0] = buf.offsets[1] = ctx.ConstU32(1);
    auto [out, ptr] = ctx.DefineBuffer(true, false, 2, BufferType::Guest, type, 1);
    auto in = spv::StorageClass::Input;
    auto index = ctx.AddGlobalVariable(ctx.TypePointer(in, type), in);
    ctx.Decorate(index, spv::Decoration::BuiltIn, spv::BuiltIn::LocalInvocationIndex);
    auto fn = ctx.OpFunction(ctx.TypeVoid(), spv::FunctionControlMask::MaskNone,
                             ctx.TypeFunction(ctx.TypeVoid()));
    ctx.AddEntryPoint(spv::ExecutionModel::GLCompute, fn, "main", index, out,
                      buf.Alias(mode != 2 ? PointerType::U32 : bits == 8 ? PointerType::U8
                                                                      : PointerType::U16).first);
    ctx.AddExecutionMode(fn, spv::ExecutionMode::LocalSize, 64u, 1u, 1u);
    ctx.AddLabel();
    Id lane = ctx.OpLoad(type, index);
    Id value = ctx.OpIAdd(type, lane, ctx.ConstU32(0xdead80a0u));
    Id result;
    ctx.null = true;
    assert(EmitLoadBufferU16(ctx, nullptr, 0, lane).value == ctx.u16_zero_value.value);
    EmitStoreBufferU16(ctx, nullptr, 0, lane, ctx.u16_zero_value);
    ctx.null = false;
    if (bits == 8) {
        if (write) EmitStoreBufferU8(ctx, nullptr, 0, lane,
                                     mode == 2 ? ctx.OpUConvert(ctx.U8, value) : value);
        result = EmitLoadBufferU8(ctx, nullptr, 0, lane);
        if (mode == 2) result = ctx.OpUConvert(type, result);
    } else {
        if (write) EmitStoreBufferU16(ctx, nullptr, 0, lane, EmitConvertU16U32(ctx, value));
        auto half = EmitLoadBufferU16(ctx, nullptr, 0, lane);
        result = write ? EmitConvertS32S16(ctx, half) : EmitConvertU32U16(ctx, half);
    }
    ctx.OpStore(ctx.OpAccessChain(ptr, out, ctx.u32_zero_value, lane), result);
    ctx.OpReturn();
    ctx.OpFunctionEnd();
    auto binary = ctx.Assemble();
    int cas = 0, reads = 0, int16 = 0, storage16 = 0;
    for (size_t i = 5; i < binary.size(); i += binary[i] >> 16) {
        auto op = spv::Op(binary[i] & 0xffff);
        cas += op == spv::Op::OpAtomicCompareExchange;
        reads += op == spv::Op::OpAtomicLoad;
        if (op == spv::Op::OpCapability) {
            int16 += binary[i+1] == u32(spv::Capability::Int16);
            storage16 += binary[i+1] == u32(spv::Capability::StorageBuffer16BitAccess);
        }
    }
    assert(cas == (write && mode != 2) && reads == 2 * cas);
    assert(int16 == profile.support_int16 && storage16 == profile.support_storage16);
    std::ofstream file(std::to_string(bits)+"-"+std::to_string(mode)+"-"+std::to_string(write)+".spv",
                       std::ios::binary);
    file.write(reinterpret_cast<char*>(binary.data()), binary.size()*4);
}
int main() {
    check_spill(false);
    check_spill(true);
    for (int bits : {8,16}) for (int mode : {0,1,2}) for (bool write : {true,false})
        emit(bits, mode, write);
}
"""
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp)
    src = path / 'packed.cpp'
    src.write_text(code)
    sources = [sirit / 'src/sirit.cpp', *sorted((sirit / 'src/instructions').glob('*.cpp'))]
    if os.getenv('SIRIT_LIB'):
        sources = [os.environ['SIRIT_LIB']]
    subprocess.run([os.getenv('CXX', 'c++'), '-std=c++20', '-I', sirit / 'include',
                    '-I', sirit / 'src', '-I', sirit / 'externals/SPIRV-Headers/include',
                    src, *sources, '-o', path / 'packed'], check=True)
    subprocess.run([path / 'packed'], cwd=tmp, check=True)
    modules = sorted(path.glob('*.spv'))
    assert len(modules) == 14
    for module in modules:
        if shutil.which('spirv-val'):
            subprocess.run(['spirv-val', '--target-env', 'vulkan1.2', module], check=True)
        if os.getenv('DETROIT_SPV_DIR'):
            shutil.copy(module, os.environ['DETROIT_SPV_DIR'])
    # Optional integration run with the Mesa software ICD (Linux, VK_DRIVER_FILES).
    if os.getenv('DETROIT_TEST_VULKAN') == '1':
        runner = Path(__file__).with_name('test_detroit_vulkan.cpp')
        subprocess.run([os.getenv('CXX', 'c++'), '-std=c++20', runner, '-l:libvulkan.so.1',
                        '-o', path / 'run-vulkan'], check=True)
        subprocess.run([path / 'run-vulkan', *(m.name for m in modules)],
                       cwd=tmp, check=True, timeout=60)
print('PASS: 14 Sirit modules, packed/native U8/U16, null bindings, U64 atomics and spill barriers')
