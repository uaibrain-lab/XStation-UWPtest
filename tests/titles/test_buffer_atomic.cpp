// SPDX-License-Identifier: GPL-2.0-or-later
// Feed decoded MUBUF atomics through the production translator and evaluate the
// resulting IR: operand words, CMPSWAP_X2 compare layout and the GLC return.
#include <cassert>
#include <cstdio>
#include <map>
#include <optional>
#include "shader_recompiler/frontend/translate/translate.h"
#include "shader_recompiler/profile.h"
#include "common/io_file.h"
#include "common/path_util.h"
#include "shader_recompiler/frontend/decode.h"
#include "shader_recompiler/ir/attribute.h"
#include "video_core/amdgpu/pixel_format.h"

// Link stubs for paths this test never executes (fetch shader dump, decoder, names).
extern "C" uint64_t runtime_disabled_optimizations;
uint64_t runtime_disabled_optimizations = 0;
#ifdef XSTATION_TITLE_TLOU // The Last of Us tree: fetch shader prebuild hooks
thread_local bool g_shader_prebuild_test = false;
thread_local const void* g_shader_fake_fetch = nullptr;
#endif
namespace Common::FS {
const std::filesystem::path& GetUserPath(PathType) { static std::filesystem::path p; return p; }
IOFile::IOFile(const std::filesystem::path&, FileAccessMode, FileType, FileShareFlag) {}
IOFile::~IOFile() {}
} // namespace Common::FS
namespace AmdGpu { std::string_view NameOf(NumberFormat) { return {}; } }
namespace Shader::IR { std::string NameOf(Attribute) { return {}; } }
namespace Shader::Gcn {
GcnInst GcnDecodeContext::decodeInstruction(GcnCodeSlice&) { std::abort(); }
} // namespace Shader::Gcn


void assert_fail_impl() { std::abort(); }
void unreachable_impl() { std::abort(); }
namespace Common::Log {
bool ShouldLog(Level) { return false; }
void Write(std::string_view, Level, const char*, int, const char*, std::string&&) {}
} // namespace Common::Log

using namespace Shader;
using O = IR::Opcode;
using V = IR::Value;
using Gop = Gcn::Opcode;

constexpr u32 VADDR = 2, VDATA = 6;
static u32 RegValue(u32 reg) { return 0x10000000u * (reg - VDATA + 1) + reg; } // distinct per VGPR
constexpr u64 ATOMIC_RESULT = 0x0123456789abcdefull;

struct Eval {
    const IR::Inst* atomic{};
    u64 operator()(V v) {
        if (v.IsImmediate())
            return v.Type() == IR::Type::U64 ? v.U64() : v.U32();
        const auto& inst = *v.Inst();
        switch (inst.GetOpcode()) {
        case O::GetVectorRegister:
            return RegValue(u32(inst.Arg(0).VectorReg()));
        case O::PackUint2x32: {
            const auto& cc = *inst.Arg(0).Inst();
            assert(cc.GetOpcode() == O::CompositeConstructU32x2);
            return (*this)(cc.Arg(0)) | ((*this)(cc.Arg(1)) << 32);
        }
        case O::CompositeExtractU32x2: {
            const auto& un = *inst.Arg(0).Inst();
            assert(un.GetOpcode() == O::UnpackUint2x32);
            const u64 whole = (*this)(un.Arg(0));
            return inst.Arg(1).U32() == 0 ? u32(whole) : u32(whole >> 32);
        }
        default:
            if (&inst == atomic)
                return ATOMIC_RESULT;
            std::fprintf(stderr, "unexpected opcode %.*s\n", int(IR::NameOf(inst.GetOpcode()).size()), IR::NameOf(inst.GetOpcode()).data());
            std::abort();
        }
    }
};

struct Case {
    Gop gcn;
    O ir;
    bool wide;
    bool cmp;
};

static void Run(const Case& c, bool glc) {
    Common::ObjectPool<IR::Inst> pool;
    IR::Block block{pool};
    Info info{};
    RuntimeInfo runtime{};
    Profile profile{};
    info.hw_stage = runtime.hw_stage = HwStage::Compute;
    info.sw_stage = runtime.sw_stage = SwStage::Compute;
    Gcn::Translator translator{info, runtime, profile};
    translator.EmitPrologue(&block);
    Gcn::GcnInst inst{};
    inst.opcode = c.gcn;
    inst.inst_class = Gcn::InstClass::VectorMemBufAtomic;
    inst.category = Gcn::InstCategory::VectorMemory;
    inst.src[0].field = inst.src[1].field = Gcn::OperandField::VectorGPR;
    inst.src[0].code = VADDR;
    inst.src[1].code = VDATA;
    inst.src[2].field = Gcn::OperandField::ScalarGPR;
    inst.src[2].code = 1; // s[4:7]
    inst.src[3].field = Gcn::OperandField::ConstZero;
    inst.control.mubuf.offen = 1;
    inst.control.mubuf.glc = glc;
    translator.EmitVectorMemory(inst);
    assert(!info.translation_failed);

    const IR::Inst* atomic = nullptr;
    std::optional<u32> writes[4];
    Eval eval;
    for (auto& i : block.Instructions()) {
        if (i.GetOpcode() == c.ir) {
            assert(!atomic);
            atomic = &i;
            eval.atomic = atomic;
        } else if (i.GetOpcode() == O::SetVectorRegister) {
            const u32 reg = u32(i.Arg(0).VectorReg());
            if (reg >= VDATA && reg < VDATA + 4)
                writes[reg - VDATA] = u32(eval(i.Arg(1)));
        }
    }
    assert(atomic && "expected IR atomic not emitted");
    const u64 lo = RegValue(VDATA), hi = RegValue(VDATA + 1);
    const u64 data = c.wide ? (lo | hi << 32) : lo;
    assert(eval(atomic->Arg(2)) == data);
    if (c.cmp) {
        const u64 cmp = c.wide ? (RegValue(VDATA + 2) | u64(RegValue(VDATA + 3)) << 32)
                               : RegValue(VDATA + 1);
        assert(eval(atomic->Arg(3)) == cmp);
    }
    if (!glc) {
        for (auto& w : writes)
            assert(!w);
        return;
    }
    // Pre-op value comes back in vdata (low word) and, for X2, vdata+1 (high word).
    assert(writes[0] && *writes[0] == u32(ATOMIC_RESULT));
    if (c.wide)
        assert(writes[1] && *writes[1] == u32(ATOMIC_RESULT >> 32));
    else
        assert(!writes[1]);
    assert(!writes[2] && !writes[3]);
}

int main() {
    const Case cases[] = {
        {Gop::BUFFER_ATOMIC_ADD_X2, O::BufferAtomicIAdd64, true, false},
        {Gop::BUFFER_ATOMIC_SMIN_X2, O::BufferAtomicSMin64, true, false},
        {Gop::BUFFER_ATOMIC_UMAX_X2, O::BufferAtomicUMax64, true, false},
        {Gop::BUFFER_ATOMIC_SUB, O::BufferAtomicISub32, false, false},
        {Gop::BUFFER_ATOMIC_CMPSWAP, O::BufferAtomicCmpSwap32, false, true},
        {Gop::BUFFER_ATOMIC_ADD, O::BufferAtomicIAdd32, false, false},
    };
    int n = 0;
    for (const auto& c : cases)
        for (bool glc : {false, true}) {
            Run(c, glc);
            ++n;
        }
    // No 64-bit IR for these in this tree: they must be rejected, never emitted as 32-bit ops.
    for (Gop op : {Gop::BUFFER_ATOMIC_SUB_X2, Gop::BUFFER_ATOMIC_AND_X2, Gop::BUFFER_ATOMIC_OR_X2,
                   Gop::BUFFER_ATOMIC_XOR_X2, Gop::BUFFER_ATOMIC_CMPSWAP_X2}) {
        Common::ObjectPool<IR::Inst> pool;
        IR::Block block{pool};
        Info info{};
        RuntimeInfo runtime{};
        Profile profile{};
        info.hw_stage = runtime.hw_stage = HwStage::Compute;
        info.sw_stage = runtime.sw_stage = SwStage::Compute;
        Gcn::Translator translator{info, runtime, profile};
        translator.EmitPrologue(&block);
        Gcn::GcnInst inst{};
        inst.opcode = op;
        inst.inst_class = Gcn::InstClass::VectorMemBufAtomic;
        inst.category = Gcn::InstCategory::VectorMemory;
        translator.EmitVectorMemory(inst);
        assert(info.translation_failed);
    }
    std::printf("PASS: %d MUBUF atomic translations (operands, X2 compare layout, GLC return)\n", n);
}
