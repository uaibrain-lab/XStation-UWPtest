// SPDX-FileCopyrightText: Copyright 2025 shadPS4 Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include "shader_recompiler/ir/ir_emitter.h"
#include "shader_recompiler/ir/program.h"
#include "shader_recompiler/profile.h"

namespace Shader::Optimization {

static bool Requires16BitSharedAtomic(const IR::Inst& inst) {
    // Nothing yet
    return false;
}

static bool Requires64BitSharedAtomic(const IR::Inst& inst) {
    switch (inst.GetOpcode()) {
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
        return true;
    default:
        return false;
    }
}

static bool IsNon32BitSharedLoadStore(const IR::Inst& inst) {
    switch (inst.GetOpcode()) {
    case IR::Opcode::LoadSharedU16:
    case IR::Opcode::LoadSharedU64:
    case IR::Opcode::WriteSharedU16:
    case IR::Opcode::WriteSharedU64:
        return true;
    default:
        return false;
    }
}

IR::Type CalculateSpecialSharedAtomicTypes(IR::Program& program) {
    IR::Type extra_atomic_types{IR::Type::Void};
    for (IR::Block* const block : program.blocks) {
        for (IR::Inst& inst : block->Instructions()) {
            if (Requires16BitSharedAtomic(inst)) {
                extra_atomic_types |= IR::Type::U16;
            }
            if (Requires64BitSharedAtomic(inst)) {
                extra_atomic_types |= IR::Type::U64;
            }
        }
    }
    return extra_atomic_types;
}

// Addition and subtraction share the same commutative modulo-2^64 reduction:
// subtracting x is adding -x. Other families must not be mixed.
static bool IsAdditiveReduction(IR::Opcode op) {
    return op == IR::Opcode::SharedAtomicIAdd64 || op == IR::Opcode::SharedAtomicISub64;
}

static bool SameReductionFamily(IR::Opcode a, IR::Opcode b) {
    return a == b || (IsAdditiveReduction(a) && IsAdditiveReduction(b));
}

// Dozen lacks 64-bit atomics. An unobserved reduction using compatible operations
// only needs its final value after synchronization. Never split CAS, observed
// results, incompatible atomic families or GDS shared across dispatches.
static void LowerUnobservedReductions(IR::Program& program) {
    using Op = IR::Opcode;
    Op reduction = Op::Void;
    for (const auto* block : program.blocks) {
        for (const auto& inst : block->Instructions()) {
            const Op op = inst.GetOpcode();
            if (op < Op::SharedAtomicIAdd32 || op > Op::SharedAtomicCmpSwap64) {
                continue;
            }
            if (inst.Flags<bool>() || inst.HasUses() ||
                (reduction != Op::Void && !SameReductionFamily(op, reduction))) {
                return;
            }
            if (op != Op::SharedAtomicIAdd64 && op != Op::SharedAtomicISub64 &&
                op != Op::SharedAtomicAnd64 && op != Op::SharedAtomicOr64 &&
                op != Op::SharedAtomicXor64) {
                return;
            }
            reduction = op;
        }
    }
    if (reduction == Op::Void) {
        return;
    }
    for (auto* block : program.blocks) {
        for (auto& inst : block->Instructions()) {
            const Op op = inst.GetOpcode();
            if (!SameReductionFamily(op, reduction)) {
                continue;
            }
            IR::IREmitter ir{*block, IR::Block::InstructionList::s_iterator_to(inst)};
            const IR::U32 base = ir.BitwiseAnd(IR::U32{inst.Arg(0)}, ir.Imm32(~7U));
            const IR::U32 upper = ir.IAdd(base, ir.Imm32(4U));
            const IR::U64 value{inst.Arg(1)};
            const IR::U64 operand = op == Op::SharedAtomicISub64
                                        ? IR::U64{ir.ISub(ir.Imm64(u64{0}), value)}
                                        : value;
            const auto pair = ir.UnpackUint2x32(operand);
            const IR::U32 lo{ir.CompositeExtract(pair, 0)};
            const IR::U32 hi{ir.CompositeExtract(pair, 1)};
            switch (op) {
            case Op::SharedAtomicISub64:
            case Op::SharedAtomicIAdd64: {
                // The fetch-add returns the unique pre-add low word. Its carry
                // contributes exactly once, regardless of high-word update order.
                const IR::U32 old = ir.SharedAtomicIAdd(base, lo, false);
                const IR::U32 carry{ir.CompositeExtract(ir.IAddCarry(old, lo), 1)};
                (void)ir.SharedAtomicIAdd(upper, ir.IAdd(hi, carry), false);
                break;
            }
            case Op::SharedAtomicAnd64:
                (void)ir.SharedAtomicAnd(base, lo, false);
                (void)ir.SharedAtomicAnd(upper, hi, false);
                break;
            case Op::SharedAtomicOr64:
                (void)ir.SharedAtomicOr(base, lo, false);
                (void)ir.SharedAtomicOr(upper, hi, false);
                break;
            case Op::SharedAtomicXor64:
                (void)ir.SharedAtomicXor(base, lo, false);
                (void)ir.SharedAtomicXor(upper, hi, false);
                break;
            default:
                UNREACHABLE();
            }
            inst.Invalidate();
        }
    }
}

// Simplifies down U16 and U64 shared memory operations to U32 when aliasing is not supported and
// atomics of the same type are not used.
void SharedMemorySimplifyPass(IR::Program& program, const Profile& profile) {
    if (program.info.hw_stage != HwStage::Compute ||
        profile.supports_workgroup_explicit_memory_layout) {
        return;
    }

    auto atomic_types = CalculateSpecialSharedAtomicTypes(program);
    if (True(atomic_types & IR::Type::U64) && !profile.supports_shared_int64_atomics &&
        !profile.supports_buffer_int64_atomics) {
        LowerUnobservedReductions(program);
        atomic_types = CalculateSpecialSharedAtomicTypes(program);
    }
    if (True(atomic_types & IR::Type::U16) && True(atomic_types & IR::Type::U64)) {
        // If both other atomic types are used, there is nothing to do.
        return;
    }

    // Iterate through shared load/store U16/U64 instructions, replacing with
    // equivalent U32 ops when the types are not needed for atomics.
    for (IR::Block* const block : program.blocks) {
        for (IR::Inst& inst : block->Instructions()) {
            if (!IsNon32BitSharedLoadStore(inst)) {
                continue;
            }
            IR::IREmitter ir{*block, IR::Block::InstructionList::s_iterator_to(inst)};
            const IR::U32 offset{inst.Arg(0)};
            if (False(atomic_types & IR::Type::U16)) {
                switch (inst.GetOpcode()) {
                case IR::Opcode::LoadSharedU16: {
                    const IR::U32 dword_offset{ir.BitwiseAnd(offset, ir.Imm32(~3U))};
                    // Read atomically: the neighboring half can be updated by another lane.
                    const IR::U32 dword_value{ir.SharedAtomicOr(
                        dword_offset, ir.Imm32(0U), inst.Flags<bool>())};
                    const IR::U32 bit_offset{
                        ir.IMul(ir.BitwiseAnd(offset, ir.Imm32(2U)), ir.Imm32(8U))};
                    const IR::U32 value{ir.BitFieldExtract(dword_value, bit_offset, ir.Imm32(16U))};
                    inst.ReplaceUsesWithAndRemove(ir.UConvert(16, value));
                    continue;
                }
                case IR::Opcode::WriteSharedU16: {
                    const IR::U32 value{ir.UConvert(32, IR::U16{inst.Arg(1)})};
                    const IR::U32 bit_offset{
                        ir.IMul(ir.BitwiseAnd(offset, ir.Imm32(2U)), ir.Imm32(8U))};
                    const IR::U32 dword_offset{ir.BitwiseAnd(offset, ir.Imm32(~3U))};
                    // Modify only the selected half. Independent halfword stores
                    // commute, unlike a non-atomic load/insert/full-word store.
                    const IR::U32 clear_bits{ir.BitFieldInsert(ir.Imm32(0U),
                        ir.BitwiseNot(value), bit_offset, ir.Imm32(16U))};
                    const IR::U32 set_bits{ir.BitFieldInsert(ir.Imm32(0U), value,
                        bit_offset, ir.Imm32(16U))};
                    (void)ir.SharedAtomicAnd(dword_offset, ir.BitwiseNot(clear_bits),
                                            inst.Flags<bool>());
                    (void)ir.SharedAtomicOr(dword_offset, set_bits, inst.Flags<bool>());
                    inst.Invalidate();
                    continue;
                }
                default:
                    break;
                }
            }
            if (False(atomic_types & IR::Type::U64)) {
                switch (inst.GetOpcode()) {
                case IR::Opcode::LoadSharedU64: {
                    const IR::U32 value0{ir.LoadShared(32, false, offset)};
                    const IR::U32 value1{ir.LoadShared(32, false, ir.IAdd(offset, ir.Imm32(4U)))};
                    const IR::Value value{ir.PackUint2x32(ir.CompositeConstruct(value0, value1))};
                    inst.ReplaceUsesWithAndRemove(value);
                    continue;
                }
                case IR::Opcode::WriteSharedU64: {
                    const IR::Value value{ir.UnpackUint2x32(IR::U64{inst.Arg(1)})};
                    const IR::U32 value0{ir.CompositeExtract(value, 0)};
                    const IR::U32 value1{ir.CompositeExtract(value, 1)};
                    ir.WriteShared(32, value0, offset);
                    ir.WriteShared(32, value1, ir.IAdd(offset, ir.Imm32(4U)));
                    inst.Invalidate();
                    continue;
                }
                default:
                    break;
                }
            }
        }
    }
}

} // namespace Shader::Optimization
