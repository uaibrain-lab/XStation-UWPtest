// SPDX-FileCopyrightText: Copyright 2024 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include "shader_recompiler/ir/ir_emitter.h"
#include "shader_recompiler/ir/passes/ir_passes.h"
#include "shader_recompiler/profile.h"

namespace Shader::Optimization {

static IR::Type SharedAccessType(const IR::Inst& inst) {
    switch (inst.GetOpcode()) {
    case IR::Opcode::LoadSharedU16:
    case IR::Opcode::WriteSharedU16:
        return IR::Type::U16;
    case IR::Opcode::LoadSharedU32:
    case IR::Opcode::WriteSharedU32:
    case IR::Opcode::SharedAtomicIAdd32:
    case IR::Opcode::SharedAtomicISub32:
    case IR::Opcode::SharedAtomicSMin32:
    case IR::Opcode::SharedAtomicUMin32:
    case IR::Opcode::SharedAtomicSMax32:
    case IR::Opcode::SharedAtomicUMax32:
    case IR::Opcode::SharedAtomicInc32:
    case IR::Opcode::SharedAtomicDec32:
    case IR::Opcode::SharedAtomicAnd32:
    case IR::Opcode::SharedAtomicOr32:
    case IR::Opcode::SharedAtomicXor32:
    case IR::Opcode::SharedAtomicCmpSwap32:
        return IR::Type::U32;
    case IR::Opcode::LoadSharedU64:
    case IR::Opcode::WriteSharedU64:
    case IR::Opcode::SharedAtomicIAdd64:
    case IR::Opcode::SharedAtomicISub64:
    case IR::Opcode::SharedAtomicSMin64:
    case IR::Opcode::SharedAtomicUMin64:
    case IR::Opcode::SharedAtomicSMax64:
    case IR::Opcode::SharedAtomicUMax64:
    case IR::Opcode::SharedAtomicInc64:
    case IR::Opcode::SharedAtomicDec64:
    case IR::Opcode::SharedAtomicAnd64:
    case IR::Opcode::SharedAtomicOr64:
    case IR::Opcode::SharedAtomicXor64:
    case IR::Opcode::SharedAtomicCmpSwap64:
        return IR::Type::U64;
    default:
        return IR::Type::Void;
    }
}

// Both GDS and spilled LDS use byte addresses. This runs after resource patching,
// so the resulting buffer instructions need element indices, not byte offsets.
IR::Type LowerSharedAccess(IR::Inst& inst, u32 binding, const IR::U32& byte_address) {
    const IR::Type type = SharedAccessType(inst);
    const u32 shift = type == IR::Type::U16 ? 1U : type == IR::Type::U32 ? 2U : 3U;
    IR::IREmitter ir{*inst.GetParent(), IR::Block::InstructionList::s_iterator_to(inst)};
    const IR::U32 handle = ir.Imm32(binding);
    const IR::U32 address = ir.ShiftRightLogical(byte_address, ir.Imm32(shift));
    switch (inst.GetOpcode()) {
    case IR::Opcode::SharedAtomicIAdd32:
    case IR::Opcode::SharedAtomicIAdd64:
        inst.ReplaceUsesWithAndRemove(
            ir.BufferAtomicIAdd(handle, address, inst.Arg(1), {}));
        break;
    case IR::Opcode::SharedAtomicISub32:
    case IR::Opcode::SharedAtomicISub64:
        inst.ReplaceUsesWithAndRemove(
            ir.BufferAtomicISub(handle, address, inst.Arg(1), {}));
        break;
    case IR::Opcode::SharedAtomicSMin32:
    case IR::Opcode::SharedAtomicUMin32:
    case IR::Opcode::SharedAtomicSMin64:
    case IR::Opcode::SharedAtomicUMin64: {
        const bool is_signed = inst.GetOpcode() == IR::Opcode::SharedAtomicSMin32 ||
                               inst.GetOpcode() == IR::Opcode::SharedAtomicSMin64;
        inst.ReplaceUsesWithAndRemove(
            ir.BufferAtomicIMin(handle, address, inst.Arg(1), is_signed, {}));
        break;
    }
    case IR::Opcode::SharedAtomicSMax32:
    case IR::Opcode::SharedAtomicUMax32:
    case IR::Opcode::SharedAtomicSMax64:
    case IR::Opcode::SharedAtomicUMax64: {
        const bool is_signed = inst.GetOpcode() == IR::Opcode::SharedAtomicSMax32 ||
                               inst.GetOpcode() == IR::Opcode::SharedAtomicSMax64;
        inst.ReplaceUsesWithAndRemove(
            ir.BufferAtomicIMax(handle, address, inst.Arg(1), is_signed, {}));
        break;
    }
    case IR::Opcode::SharedAtomicInc32:
        inst.ReplaceUsesWithAndRemove(ir.BufferAtomicInc(handle, address, {}));
        break;
    case IR::Opcode::SharedAtomicDec32:
        inst.ReplaceUsesWithAndRemove(ir.BufferAtomicDec(handle, address, {}));
        break;
    case IR::Opcode::SharedAtomicInc64:
    case IR::Opcode::SharedAtomicDec64: {
        const u64 delta = inst.GetOpcode() == IR::Opcode::SharedAtomicInc64 ? u64{1} : ~u64{0};
        inst.ReplaceUsesWithAndRemove(ir.BufferAtomicIAdd(handle, address, ir.Imm64(delta), {}));
        break;
    }
    case IR::Opcode::SharedAtomicAnd32:
    case IR::Opcode::SharedAtomicAnd64:
        inst.ReplaceUsesWithAndRemove(ir.BufferAtomicAnd(handle, address, inst.Arg(1), {}));
        break;
    case IR::Opcode::SharedAtomicOr32:
    case IR::Opcode::SharedAtomicOr64:
        inst.ReplaceUsesWithAndRemove(ir.BufferAtomicOr(handle, address, inst.Arg(1), {}));
        break;
    case IR::Opcode::SharedAtomicXor32:
    case IR::Opcode::SharedAtomicXor64:
        inst.ReplaceUsesWithAndRemove(ir.BufferAtomicXor(handle, address, inst.Arg(1), {}));
        break;
    case IR::Opcode::SharedAtomicCmpSwap32:
    case IR::Opcode::SharedAtomicCmpSwap64:
        inst.ReplaceUsesWithAndRemove(
            ir.BufferAtomicCmpSwap(handle, address, inst.Arg(1), inst.Arg(2), {}));
        break;
    case IR::Opcode::LoadSharedU16:
        inst.ReplaceUsesWithAndRemove(ir.LoadBufferU16(handle, address, {}));
        break;
    case IR::Opcode::LoadSharedU32:
        inst.ReplaceUsesWithAndRemove(ir.LoadBufferU32(1, handle, address, {}));
        break;
    case IR::Opcode::LoadSharedU64:
        inst.ReplaceUsesWithAndRemove(ir.LoadBufferU64(handle, address, {}));
        break;
    case IR::Opcode::WriteSharedU16:
        ir.StoreBufferU16(handle, address, IR::U16{inst.Arg(1)}, {});
        inst.Invalidate();
        break;
    case IR::Opcode::WriteSharedU32:
        ir.StoreBufferU32(1, handle, address, inst.Arg(1), {});
        inst.Invalidate();
        break;
    case IR::Opcode::WriteSharedU64:
        ir.StoreBufferU64(handle, address, IR::U64{inst.Arg(1)}, {});
        inst.Invalidate();
        break;
    default:
        UNREACHABLE();
    }
    return type;
}

void SharedMemoryToStoragePass(IR::Program& program, const RuntimeInfo& runtime_info,
                               const Profile& profile) {
    if (program.info.hw_stage != HwStage::Compute) {
        return;
    }

    // Run this pass if:
    // * There are shared memory instructions.
    // * One of the following is true:
    //   * Requested shared memory size is too large for the host shared memory.
    //   * Workgroup explicit memory is not supported and multiple shared memory types are used.
    const u32 shared_memory_size = runtime_info.hw.cs.shared_memory_size;
    IR::Type used_types{IR::Type::Void};
    for (const auto* block : program.blocks) {
        for (const auto& inst : block->Instructions()) {
            used_types |= SharedAccessType(inst);
        }
    }
    if (used_types == IR::Type::Void || (shared_memory_size <= profile.max_shared_memory_size &&
                                         (profile.supports_workgroup_explicit_memory_layout ||
                                          std::popcount(static_cast<u32>(used_types)) == 1))) {
        return;
    }

    // Add a buffer binding for shared memory storage buffer.
    const u32 binding = static_cast<u32>(program.info.buffers.size());
    program.info.buffers.push_back(BufferResource{
        .used_types = used_types,
        .buffer_type = BufferType::SharedMemory,
        .is_written = true,
    });

    for (IR::Block* const block : program.blocks) {
        for (IR::Inst& inst : block->Instructions()) {
            if (SharedAccessType(inst) == IR::Type::Void) {
                continue;
            }
            IR::IREmitter ir{*block, IR::Block::InstructionList::s_iterator_to(inst)};
            const IR::U32 offset = ir.IMul(ir.GetAttributeU32(IR::Attribute::WorkgroupIndex),
                                           ir.Imm32(shared_memory_size));
            const IR::U32 byte_address = ir.IAdd(IR::U32{inst.Arg(0)}, offset);
            LowerSharedAccess(inst, binding, byte_address);
        }
    }
}

} // namespace Shader::Optimization
