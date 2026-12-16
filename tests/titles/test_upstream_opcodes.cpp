// SPDX-License-Identifier: GPL-2.0-or-later
// Opcodes backported from upstream shadPS4 (1527741) through one title's production translator
// (God of War / The Last of Us):
// S_BFM_B64 value semantics, S_GETREG_B32 (supported selector and guest rejection), S_SLEEP,
// BUFFER_WBINVL1(_SC) as a device barrier, IMAGE_SAMPLE_D_CL and IMAGE_GATHER4_C_L flags.
#include <cassert>
#include <cstdio>
#include <map>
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
using Gop = Gcn::Opcode;

struct Harness {
    Common::ObjectPool<IR::Inst> pool;
    IR::Block block{pool};
    Info info{};
    RuntimeInfo runtime{};
    Profile profile{};
    std::optional<Gcn::Translator> tr;
    explicit Harness(bool fragment = false) {
        info.hw_stage = runtime.hw_stage = fragment ? HwStage::Fragment : HwStage::Compute;
        info.sw_stage = runtime.sw_stage = fragment ? SwStage::Fragment : SwStage::Compute;
        tr.emplace(info, runtime, profile);
        tr->EmitPrologue(&block);
    }
    std::vector<const IR::Inst*> Find(O op) const {
        std::vector<const IR::Inst*> out;
        for (const auto& i : block.Instructions())
            if (i.GetOpcode() == op)
                out.push_back(&i);
        return out;
    }
};

static u64 Eval(const IR::Value& v) {
    if (v.IsImmediate())
        return v.Type() == IR::Type::U64 ? v.U64() : v.U32();
    const IR::Inst& i = *v.Inst();
    switch (i.GetOpcode()) {
    case O::BitwiseAnd32:
        return u32(Eval(i.Arg(0)) & Eval(i.Arg(1)));
    case O::ShiftLeftLogical64:
        return Eval(i.Arg(0)) << Eval(i.Arg(1));
    case O::ISub64:
        return Eval(i.Arg(0)) - Eval(i.Arg(1));
    case O::CompositeExtractU32x2: {
        const IR::Inst& un = *i.Arg(0).Inst();
        assert(un.GetOpcode() == O::UnpackUint2x32);
        const u64 w = Eval(un.Arg(0));
        return i.Arg(1).U32() == 0 ? u32(w) : u32(w >> 32);
    }
    default:
        std::fprintf(stderr, "unexpected %.*s\n", int(IR::NameOf(i.GetOpcode()).size()),
                     IR::NameOf(i.GetOpcode()).data());
        std::abort();
    }
}

static Gcn::GcnInst Scalar(Gop op, Gcn::InstClass cls, Gcn::InstCategory cat) {
    Gcn::GcnInst inst{};
    inst.opcode = op;
    inst.inst_class = cls;
    inst.category = cat;
    return inst;
}

static void TestBfm64() {
    int checked = 0;
    for (u32 width : {0u, 1u, 5u, 31u, 32u, 33u, 63u, 64u, 65u, 100u}) {
        for (u32 shift : {0u, 1u, 7u, 31u, 32u, 40u, 63u, 64u, 70u}) {
            Harness h;
            auto inst = Scalar(Gop::S_BFM_B64, Gcn::InstClass::ScalarBitField,
                               Gcn::InstCategory::ScalarALU);
            inst.src[0].field = inst.src[1].field = Gcn::OperandField::LiteralConst;
            inst.src[0].code = width;
            inst.src[1].code = shift;
            inst.dst[0].field = Gcn::OperandField::ScalarGPR;
            inst.dst[0].code = 10;
            inst.src_count = 2;
            h.tr->EmitScalarAlu(inst);
            assert(!h.info.translation_failed);
            std::map<u32, u32> regs;
            for (const auto* s : h.Find(O::SetScalarRegister))
                regs[u32(s->Arg(0).ScalarReg())] = u32(Eval(s->Arg(1)));
            const u32 w = width & 63, sh = shift & 63;
            const u64 expect = ((u64(1) << w) - 1) << sh; // GCN3 ISA: S0[5:0], S1[5:0]
            assert(regs.size() == 2 && regs[10] == u32(expect) && regs[11] == u32(expect >> 32));
            ++checked;
        }
    }
    std::printf("S_BFM_B64: %d width/shift pairs match ((1<<w)-1)<<s\n", checked);
}

static void TestGetreg() {
    { // HW_ID.SE_ID: register 4, offset 13, width 2 -> single virtual shader engine
        Harness h;
        auto inst = Scalar(Gop::S_GETREG_B32, Gcn::InstClass::ScalarProgFlow,
                           Gcn::InstCategory::FlowControl);
        inst.control.sopk.simm = u16(4 | (13 << 6) | ((2 - 1) << 11));
        inst.dst[0].field = Gcn::OperandField::ScalarGPR;
        inst.dst[0].code = 3;
        h.tr->EmitFlowControl(inst);
        assert(!h.info.translation_failed);
        const auto sets = h.Find(O::SetScalarRegister);
        assert(sets.size() == 1 && sets[0]->Arg(1).IsImmediate() && sets[0]->Arg(1).U32() == 0);
    }
    for (u16 selector : {u16(1 | (0 << 6) | (31 << 11)),   // MODE register
                         u16(4 | (0 << 6) | (3 << 11)),    // HW_ID wave id: not emulated
                         u16(4 | (13 << 6) | (3 << 11))}) { // runs past bit 14
        Harness h;
        auto inst = Scalar(Gop::S_GETREG_B32, Gcn::InstClass::ScalarProgFlow,
                           Gcn::InstCategory::FlowControl);
        inst.control.sopk.simm = selector;
        inst.dst[0].field = Gcn::OperandField::ScalarGPR;
        h.tr->EmitFlowControl(inst);
        assert(h.info.translation_failed && "unsupported selector must reject, not abort");
        assert(h.Find(O::SetScalarRegister).empty());
    }
    std::printf("S_GETREG_B32: SE_ID returns 0; 3 unsupported selectors rejected cleanly\n");
}

static void TestSleepAndCache() {
    {
        Harness h;
        auto inst = Scalar(Gop::S_SLEEP, Gcn::InstClass::ScalarSync, Gcn::InstCategory::FlowControl);
        const size_t before = h.block.Instructions().size();
        h.tr->EmitFlowControl(inst);
        assert(!h.info.translation_failed && h.block.Instructions().size() == before);
    }
    for (Gop op : {Gop::BUFFER_WBINVL1, Gop::BUFFER_WBINVL1_SC}) {
        Harness h;
        auto inst = Scalar(op, Gcn::InstClass::VectorMemL1Cache, Gcn::InstCategory::VectorMemory);
        h.tr->EmitVectorMemory(inst);
        assert(!h.info.translation_failed && h.Find(O::DeviceMemoryBarrier).size() == 1);
    }
    std::printf("S_SLEEP emits nothing; BUFFER_WBINVL1(_SC) emit one device barrier\n");
}

static void TestImage(Gop op, bool gather) {
    Harness h(true);
    Gcn::GcnInst inst{};
    inst.opcode = op;
    inst.inst_class = Gcn::InstClass::VectorMemImgSmp;
    inst.category = Gcn::InstCategory::VectorMemory;
    inst.src[0].field = Gcn::OperandField::VectorGPR;
    inst.src[0].code = 4;
    inst.src[2].field = inst.src[3].field = Gcn::OperandField::ScalarGPR;
    inst.src[2].code = 2;
    inst.src[3].code = 4;
    inst.dst[0].field = Gcn::OperandField::VectorGPR;
    inst.dst[0].code = 20;
    inst.control.mimg.dmask = gather ? 1 : 0xF;
    using M = Gcn::MimgModifier; // what decode.cpp assigns to these two opcodes
    inst.control.mimg.mod = gather ? Gcn::MimgModifierFlags(M::Pcf, M::Lod).raw()
                                   : Gcn::MimgModifierFlags(M::Derivative, M::LodClamp).raw();
    h.tr->EmitVectorMemory(inst);
    assert(!h.info.translation_failed);
    const auto samples = h.Find(O::ImageSampleRaw);
    assert(samples.size() == 1);
    const auto ti = samples[0]->Flags<IR::TextureInstInfo>();
    if (gather) {
        assert(ti.is_gather && ti.is_depth && ti.has_lod && !ti.has_lod_clamp);
    } else {
        assert(ti.has_derivatives && ti.has_lod_clamp && !ti.has_lod && !ti.is_gather);
    }
}

int main() {
    TestBfm64();
    TestGetreg();
    TestSleepAndCache();
    TestImage(Gop::IMAGE_SAMPLE_D_CL, false);
    TestImage(Gop::IMAGE_GATHER4_C_L, true);
    std::printf("IMAGE_SAMPLE_D_CL: derivatives+lod clamp; IMAGE_GATHER4_C_L: gather+compare+lod\n");
    std::printf("PASS: upstream opcode backports through the production translator\n");
}
