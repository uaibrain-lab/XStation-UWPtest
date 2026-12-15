// SPDX-License-Identifier: GPL-2.0-or-later
// Link the production IR and lowering pass. Only platform logging/assert hooks are local.
#include <cassert>
#include <cstdio>
#include <iterator>
#include "shader_recompiler/frontend/translate/translate.h"
#include "shader_recompiler/ir/passes/ir_passes.h"
#include "shader_recompiler/profile.h"

void assert_fail_impl() { std::abort(); }
void unreachable_impl() { std::abort(); }
namespace Common::Log {
bool ShouldLog(Level) { return false; }
void Write(std::string_view, Level, const char*, int, const char*, std::string&&) {}
} // namespace Common::Log

using namespace Shader;
using O = IR::Opcode;
using V = IR::Value;

static u32 Evaluate(V v, u32 group) {
    if (v.IsImmediate())
        return v.U32();
    const auto& inst = *v.Inst();
    switch (inst.GetOpcode()) {
    case O::GetAttributeU32:
        assert(inst.Arg(0).Attribute() == IR::Attribute::WorkgroupIndex);
        return group;
    case O::IMul32:
        return Evaluate(inst.Arg(0), group) * Evaluate(inst.Arg(1), group);
    case O::IAdd32:
        return Evaluate(inst.Arg(0), group) + Evaluate(inst.Arg(1), group);
    case O::ShiftRightLogical32:
        return Evaluate(inst.Arg(0), group) >> inst.Arg(1).U32();
    default:
        std::abort();
    }
}

static void Check(O op, O expected, u32 width, bool spill = true) {
    Common::ObjectPool<IR::Inst> pool;
    IR::Block block{pool};
    Info info{};
    info.hw_stage = HwStage::Compute;
    info.buffers.emplace_back(); // Binding zero belongs to the guest.
    IR::Program program{info};
    program.blocks.push_back(&block);
    RuntimeInfo runtime{};
    runtime.hw.cs.shared_memory_size = 512;
    Profile profile{};
    profile.max_shared_memory_size = spill ? 256 : 512;
    const V address{512u - width};
    const V data = width == 8   ? V{u64{0x123456789abcdef0}}
                   : width == 4 ? V{0x12345678u}
                                : V{u16{0x8765}};
    const V compare = width == 8 ? V{u64{0xfedcba9876543210}} : V{0xabcdef01u};
    switch (IR::NumArgsOf(op)) {
    case 1:
        block.AppendNewInst(op, {address});
        break;
    case 2:
        block.AppendNewInst(op, {address, data});
        break;
    case 3:
        block.AppendNewInst(op, {address, data, compare});
        break;
    default:
        std::abort();
    }
    Optimization::SharedMemoryToStoragePass(program, runtime, profile);
    if (!spill) {
        assert(info.buffers.size() == 1 && block.begin()->GetOpcode() == op);
        return;
    }
    assert(info.buffers.size() == 2 && info.buffers[1].is_written);
    assert(info.buffers[1].buffer_type == BufferType::SharedMemory);
    assert(info.buffers[1].used_types == (width == 8   ? IR::Type::U64
                                          : width == 4 ? IR::Type::U32
                                                       : IR::Type::U16));
    int count = 0;
    for (auto& inst : block.Instructions()) {
        if (inst.GetOpcode() != expected)
            continue;
        ++count;
        assert(inst.Arg(0).U32() == 1);
        for (u32 group : {0u, 1u, 7u}) {
            assert(Evaluate(inst.Arg(1), group) == (group + 1) * 512 / width - 1);
        }
        assert(IR::TypeOf(expected) == IR::TypeOf(op));
        if (op == O::SharedAtomicInc64 || op == O::SharedAtomicDec64) {
            assert(inst.Arg(2).U64() == (op == O::SharedAtomicInc64 ? u64{1} : ~u64{0}));
        } else if (inst.NumArgs() >= 3) {
            assert(inst.Arg(2) == data);
            if (inst.NumArgs() == 4)
                assert(inst.Arg(3) == compare);
        }
        if (op >= O::SharedAtomicIAdd32 && op <= O::SharedAtomicCmpSwap64) {
            assert(inst.MayHaveSideEffects() && Optimization::IsBufferAtomic(inst));
        }
    }
    assert(count == 1);
}

// Feed decoded DS operations through the real translator. Evaluate only the
// integer instructions in their resulting SSA graphs.
using DS = Gcn::Opcode;
static void Translate(Info& info, IR::Block& block, DS op, u32 offset, bool gds) {
    RuntimeInfo runtime{};
    Profile profile{};
    info.hw_stage = runtime.hw_stage = HwStage::Compute;
    info.sw_stage = runtime.sw_stage = SwStage::Compute;
    Gcn::Translator translator{info, runtime, profile};
    translator.EmitPrologue(&block);
    Gcn::GcnInst inst{};
    inst.opcode = op;
    inst.src[0].field = inst.src[1].field = inst.dst[0].field = Gcn::OperandField::VectorGPR;
    inst.src[0].code = 4;
    inst.src[1].code = 6;
    inst.dst[0].code = 8;
    inst.control.ds.offset0 = offset & 255;
    inst.control.ds.offset1 = offset >> 8;
    inst.control.ds.gds = gds;
    translator.EmitDataShare(inst);
    assert(!info.translation_failed);
}

static u32 Eval(V v, u32 word, u32 old = 0) {
    if (v.IsImmediate())
        return v.U32();
    auto& inst = *v.Inst();
    const auto arg = [&](int n) { return Eval(inst.Arg(n), word, old); };
    switch (inst.GetOpcode()) {
    case O::GetVectorRegister:
        return u32(inst.Arg(0).VectorReg()) == 4 ? 4 : 0xdeadbe80;
    case O::IAdd32:
        return arg(0) + arg(1);
    case O::IMul32:
        return arg(0) * arg(1);
    case O::BitwiseAnd32:
        return arg(0) & arg(1);
    case O::BitwiseNot32:
        return ~arg(0);
    case O::BitFieldInsert32:
        return (arg(1) & 255) << arg(2);
    case O::BitFieldUExtract:
        return (arg(0) >> arg(1)) & 255;
    case O::BitFieldSExtract:
        return u32(s8(arg(0) >> arg(1)));
    case O::SharedAtomicOr32:
        return word;
    case O::LoadSharedU16:
        return (word >> ((arg(0) & 2) * 8)) & 65535;
    case O::ConvertS32S16:
        return u32(s16(arg(0)));
    case O::ConvertU32U16:
        return arg(0);
    case O::SharedAtomicIAdd32:
        return old;
    case O::CompositeExtractU32x2: {
        const auto* pair = inst.Arg(0).Inst();
        if (pair->GetOpcode() == O::UnpackUint2x32) {
            const auto operand = pair->Arg(0);
            const u64 bits = operand.IsImmediate()
                                 ? operand.U64()
                                 : operand.Inst()->Arg(0).U64() - operand.Inst()->Arg(1).U64();
            return u32(bits >> (32 * arg(1)));
        }
        assert(pair->GetOpcode() == O::IAddCarry32 && arg(1) == 1);
        return u32((u64(Eval(pair->Arg(0), word, old)) + Eval(pair->Arg(1), word, old)) >> 32);
    }
    default:
        std::abort();
    }
}

static void CheckNarrow(DS op, u32 lane, bool gds) {
    Common::ObjectPool<IR::Inst> pool;
    IR::Block block{pool};
    Info info{};
    Translate(info, block, op, 256 + lane, gds);
    constexpr u32 word = 0xff807f01;
    u32 memory = word;
    int accesses = 0, outputs = 0;
    for (auto& inst : block.Instructions()) {
        const auto code = inst.GetOpcode();
        if (code == O::SharedAtomicOr32 || code == O::SharedAtomicAnd32 ||
            code == O::LoadSharedU16) {
            assert(inst.Flags<bool>() == gds);
            assert(Eval(inst.Arg(0), word) == (code == O::LoadSharedU16 ? 260 + lane : 260));
            if (code == O::SharedAtomicAnd32)
                memory &= Eval(inst.Arg(1), word);
            if (code == O::SharedAtomicOr32)
                memory |= Eval(inst.Arg(1), word);
            ++accesses;
        }
        if (code == O::SetVectorRegister && u32(inst.Arg(0).VectorReg()) == 8) {
            const u32 raw = word >> (lane * 8);
            const u32 expected = op == DS::DS_READ_U8    ? u8(raw)
                                 : op == DS::DS_READ_I8  ? u32(s8(raw))
                                 : op == DS::DS_READ_U16 ? u16(raw)
                                                         : u32(s16(raw));
            assert(Eval(inst.Arg(1), word) == expected);
            ++outputs;
        }
    }
    if (op == DS::DS_WRITE_B8) {
        assert(accesses == 2 && outputs == 0);
        assert(memory == ((word & ~(255u << (8 * lane))) | (128u << (8 * lane))));
    } else {
        assert(accesses == 1 && outputs == 1 && memory == word);
    }
}

static void CheckReduction(O op, O narrow, bool observed, bool mixed, bool native) {
    Common::ObjectPool<IR::Inst> pool;
    IR::Block block{pool};
    Info info{};
    info.hw_stage = HwStage::Compute;
    IR::Program program{info};
    program.blocks.push_back(&block);
    Profile profile{};
    profile.supports_shared_int64_atomics = native;
    constexpr u64 delta = 0x12345678fffffffeULL;
    block.AppendNewInst(op, {V{24u}, V{delta}});
    if (observed)
        block.AppendNewInst(O::UnpackUint2x32, {V{&*block.begin()}});
    if (mixed)
        block.AppendNewInst(O::SharedAtomicAnd32, {V{8u}, V{0u}});
    Optimization::SharedMemorySimplifyPass(program, profile);
    if (observed || mixed || native) {
        assert(block.begin()->GetOpcode() == op);
        return;
    }
    int count = 0;
    for (auto& inst : block.Instructions()) {
        assert(inst.GetOpcode() != op);
        if (inst.GetOpcode() != narrow)
            continue;
        assert(Eval(inst.Arg(0), 0) == 24 + 4 * count);
        for (u32 old : {0u, 1u, 2u, 0xfffffffeu, 0xffffffffu}) {
            const u64 carry = narrow == O::SharedAtomicIAdd32 ? old : 0;
            const u64 bits = op == O::SharedAtomicISub64 ? -delta : delta;
            assert(Eval(inst.Arg(1), 0, old) == (count ? u32((bits + carry) >> 32) : u32(bits)));
        }
        ++count;
    }
    assert(count == 2);
}

// Mixed ADD/SUB is one additive family. Check both orderings and carry/borrow
// against the original modulo-2^64 result, without accepting observed or GDS atomics.
static void CheckMixedAdditiveReduction(bool reverse, bool observed, bool gds,
                                        bool incompatible, bool native) {
    Common::ObjectPool<IR::Inst> pool;
    IR::Block block{pool};
    Info info{};
    info.hw_stage = HwStage::Compute;
    IR::Program program{info};
    program.blocks.push_back(&block);
    Profile profile{};
    profile.supports_shared_int64_atomics = native;
    constexpr u64 delta = 0x12345678fffffffeULL;
    constexpr u64 subtract = 0xfedcba9800000003ULL;
    const O first = reverse ? O::SharedAtomicISub64 : O::SharedAtomicIAdd64;
    const O second = incompatible ? O::SharedAtomicXor64 :
                     reverse ? O::SharedAtomicIAdd64 : O::SharedAtomicISub64;
    block.AppendNewInst(first, {V{24u}, V{reverse ? subtract : delta}});
    block.AppendNewInst(second, {V{24u}, V{reverse ? delta : subtract}});
    if (gds)
        std::next(block.begin())->SetFlags(true);
    if (observed)
        block.AppendNewInst(O::UnpackUint2x32, {V{&*block.begin()}});
    Optimization::SharedMemorySimplifyPass(program, profile);
    if (observed || gds || incompatible || native) {
        assert(block.begin()->GetOpcode() == first);
        return;
    }
    for (u64 initial : {u64{0}, u64{1}, u64{0xffffffff}, u64{0xffffffffffffffffULL}}) {
        u32 lo = u32(initial), hi = u32(initial >> 32), old = 0;
        int count = 0;
        for (auto& inst : block.Instructions()) {
            assert(inst.GetOpcode() != first && inst.GetOpcode() != second);
            if (inst.GetOpcode() != O::SharedAtomicIAdd32)
                continue;
            assert(Eval(inst.Arg(0), 0) == 24 + 4 * (count % 2));
            if (count % 2 == 0) {
                old = lo;
                lo += Eval(inst.Arg(1), 0, old);
            } else {
                hi += Eval(inst.Arg(1), 0, old);
            }
            ++count;
        }
        assert(count == 4);
        assert((u64(hi) << 32 | lo) == initial + delta - subtract);
    }
}

static void CheckAtomic(DS opcode, O expected, int outputs) {
    Common::ObjectPool<IR::Inst> pool;
    IR::Block block{pool};
    Info info{};
    Translate(info, block, opcode, 260, false);
    int found = 0, written = 0;
    for (auto& inst : block.Instructions()) {
        if (inst.GetOpcode() == expected) {
            assert(Eval(inst.Arg(0), 0) == 264);
            assert(inst.HasUses() == (outputs != 0));
            ++found;
        }
        if (inst.GetOpcode() == O::SetVectorRegister && u32(inst.Arg(0).VectorReg()) >= 8) {
            ++written;
        }
    }
    assert(found == 1 && written == outputs);
}

static void CheckDataShare() {
    CheckAtomic(DS::DS_MIN_RTN_I32, O::SharedAtomicSMin32, 1);
    CheckAtomic(DS::DS_MAX_RTN_I32, O::SharedAtomicSMax32, 1);
#define CHECK_DS(name, type, op)                                                                   \
    CheckAtomic(DS::DS_##name##_##type, O::SharedAtomic##op, 0);                                   \
    CheckAtomic(DS::DS_##name##_RTN_##type, O::SharedAtomic##op, 2)
    CHECK_DS(ADD, U64, IAdd64);
    CHECK_DS(SUB, U64, ISub64);
    CHECK_DS(MIN, U64, UMin64);
    CHECK_DS(MIN, I64, SMin64);
    CHECK_DS(MAX, U64, UMax64);
    CHECK_DS(MAX, I64, SMax64);
    CHECK_DS(AND, B64, And64);
    CHECK_DS(OR, B64, Or64);
    CHECK_DS(XOR, B64, Xor64);
#undef CHECK_DS
    for (bool gds : {false, true}) {
        for (u32 lane = 0; lane < 4; ++lane) {
            for (auto op : {DS::DS_READ_U8, DS::DS_READ_I8, DS::DS_WRITE_B8})
                CheckNarrow(op, lane, gds);
            if (lane % 2 == 0) {
                CheckNarrow(DS::DS_READ_U16, lane, gds);
                CheckNarrow(DS::DS_READ_I16, lane, gds);
            }
        }
    }
    for (const auto [wide, narrow] : {std::pair{O::SharedAtomicIAdd64, O::SharedAtomicIAdd32},
                                      {O::SharedAtomicISub64, O::SharedAtomicIAdd32},
                                      {O::SharedAtomicAnd64, O::SharedAtomicAnd32},
                                      {O::SharedAtomicOr64, O::SharedAtomicOr32},
                                      {O::SharedAtomicXor64, O::SharedAtomicXor32}}) {
        for (int choice = 0; choice < 4; ++choice)
            CheckReduction(wide, narrow, choice == 1, choice == 2, choice == 3);
    }
    for (bool reverse : {false, true}) {
        CheckMixedAdditiveReduction(reverse, false, false, false, false);
        CheckMixedAdditiveReduction(reverse, true, false, false, false);
        CheckMixedAdditiveReduction(reverse, false, true, false, false);
        CheckMixedAdditiveReduction(reverse, false, false, true, false);
        CheckMixedAdditiveReduction(reverse, false, false, false, true);
    }
    std::puts("PASS: 32 DS subword translations, 20 atomic translations, 20 reduction policies and 10 mixed-additive cases");
}

int main() {
    CheckDataShare();
    Check(O::LoadSharedU32, O::LoadBufferU32, 4, false);
    Check(O::LoadSharedU16, O::LoadBufferU16, 2);
    Check(O::LoadSharedU32, O::LoadBufferU32, 4);
    Check(O::LoadSharedU64, O::LoadBufferU64, 8);
    Check(O::WriteSharedU16, O::StoreBufferU16, 2);
    Check(O::WriteSharedU32, O::StoreBufferU32, 4);
    Check(O::WriteSharedU64, O::StoreBufferU64, 8);
#define CHECK_BOTH(op)                                                                             \
    Check(O::SharedAtomic##op##32, O::BufferAtomic##op##32, 4);                                    \
    Check(O::SharedAtomic##op##64, O::BufferAtomic##op##64, 8)
    CHECK_BOTH(IAdd);
    CHECK_BOTH(ISub);
    CHECK_BOTH(SMin);
    CHECK_BOTH(UMin);
    CHECK_BOTH(SMax);
    CHECK_BOTH(UMax);
    CHECK_BOTH(And);
    CHECK_BOTH(Or);
    CHECK_BOTH(Xor);
    CHECK_BOTH(CmpSwap);
#undef CHECK_BOTH
    Check(O::SharedAtomicInc32, O::BufferAtomicInc32, 4);
    Check(O::SharedAtomicDec32, O::BufferAtomicDec32, 4);
    Check(O::SharedAtomicInc64, O::BufferAtomicIAdd64, 8);
    Check(O::SharedAtomicDec64, O::BufferAtomicIAdd64, 8);
    std::puts("PASS: 30 shared operations at three workgroup boundaries and native fit");
}
