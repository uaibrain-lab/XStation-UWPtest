// SPDX-License-Identifier: GPL-2.0-or-later
// DS_{MIN,MAX}[_RTN]_F32 through the production translator, executed against a simulated LDS
// word under random interleavings of many lanes: the final value must equal the float min/max
// of all inputs and each lane's return must be the memory value right before its effective
// atomic (the other atomic of the pair must be a no-op).
#include <algorithm>
#include <bit>
#include <cassert>
#include <cmath>
#include <cstdio>
#include <map>
#include <random>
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
constexpr u32 VADDR = 11, VDATA = 12, VDST = 17; // clear of the compute prologue's v0-v2

struct Program {
    Common::ObjectPool<IR::Inst> pool;
    IR::Block block{pool};
    Info info{};
    RuntimeInfo runtime{};
    Profile profile{};
    std::vector<const IR::Inst*> atomics;
    const IR::Inst* ret = nullptr;
    explicit Program(Gop op, bool rtn) {
        info.hw_stage = runtime.hw_stage = HwStage::Compute;
        info.sw_stage = runtime.sw_stage = SwStage::Compute;
        Gcn::Translator tr{info, runtime, profile};
        tr.EmitPrologue(&block);
        Gcn::GcnInst inst{};
        inst.opcode = op;
        inst.inst_class = Gcn::InstClass::DsAtomicArith32;
        inst.category = Gcn::InstCategory::DataShare;
        inst.src[0].field = inst.src[1].field = Gcn::OperandField::VectorGPR;
        inst.src[0].code = VADDR;
        inst.src[1].code = VDATA;
        inst.dst[0].field = Gcn::OperandField::VectorGPR;
        inst.dst[0].code = VDST;
        inst.control.ds.offset0 = 8; // address = vaddr + 8
        tr.EmitDataShare(inst);
        assert(!info.translation_failed);
        for (const auto& i : block.Instructions()) {
            switch (i.GetOpcode()) {
            case O::SharedAtomicSMax32: case O::SharedAtomicSMin32:
            case O::SharedAtomicUMax32: case O::SharedAtomicUMin32:
                atomics.push_back(&i);
                break;
            case O::SetVectorRegister:
                if (u32(i.Arg(0).VectorReg()) == VDST) {
                    assert(!ret);
                    ret = &i;
                }
                break;
            default:
                break;
            }
        }
        assert(atomics.size() == 2 && bool(ret) == rtn);
    }
};

// Per-lane evaluation of the emitted IR; atomics read results recorded by the scheduler.
struct Lane {
    u32 vaddr, data;
    std::map<const IR::Inst*, u32> atomic_result;
    u32 Eval(const IR::Value& v) const {
        if (v.IsImmediate())
            return v.U32();
        const IR::Inst& i = *v.Inst();
        switch (i.GetOpcode()) {
        case O::GetVectorRegister:
            return u32(i.Arg(0).VectorReg()) == VADDR ? vaddr : data;
        case O::IAdd32: return Eval(i.Arg(0)) + Eval(i.Arg(1));
        case O::SelectU32: return EvalU1(i.Arg(0)) ? Eval(i.Arg(1)) : Eval(i.Arg(2));
        default: return atomic_result.at(&i);
        }
    }
    bool EvalU1(const IR::Value& v) const {
        const IR::Inst& i = *v.Inst();
        assert(i.GetOpcode() == O::SLessThan32);
        return s32(Eval(i.Arg(0))) < s32(Eval(i.Arg(1)));
    }
};

static u32 Apply(O op, u32 mem, u32 v) {
    switch (op) {
    case O::SharedAtomicSMax32: return u32(std::max(s32(mem), s32(v)));
    case O::SharedAtomicSMin32: return u32(std::min(s32(mem), s32(v)));
    case O::SharedAtomicUMax32: return std::max(mem, v);
    default: return std::min(mem, v);
    }
}

static float F(u32 b) { return std::bit_cast<float>(b); }

int main() {
    std::mt19937 rng(1234);
    std::uniform_real_distribution<float> dist(-1e6f, 1e6f);
    const float specials[] = {0.f, -0.f, 1.f, -1.f, 1e-38f, -1e-38f, 3e38f, -3e38f,
                              std::numeric_limits<float>::infinity(),
                              -std::numeric_limits<float>::infinity(), 1.4e-45f, -1.4e-45f};
    int runs = 0;
    for (bool is_max : {false, true}) {
        for (bool rtn : {false, true}) {
            const Gop op = is_max ? (rtn ? Gop::DS_MAX_RTN_F32 : Gop::DS_MAX_F32)
                                  : (rtn ? Gop::DS_MIN_RTN_F32 : Gop::DS_MIN_F32);
            Program prog(op, rtn);
            for (int trial = 0; trial < 3000; ++trial) {
                const int lanes = 1 + trial % 64;
                std::vector<Lane> lane(lanes);
                float init = trial % 7 == 0 ? specials[trial % 12] : dist(rng);
                u32 mem = std::bit_cast<u32>(init);
                float expect = init;
                for (auto& l : lane) {
                    const float v = rng() % 4 == 0 ? specials[rng() % 12] : dist(rng);
                    l.vaddr = 0x40;
                    l.data = std::bit_cast<u32>(v);
                    expect = is_max ? std::fmax(expect, v) : std::fmin(expect, v);
                }
                // Random interleaving: each lane issues its two atomics in program order.
                std::vector<int> order;
                for (int i = 0; i < lanes; ++i) order.insert(order.end(), {i, i});
                std::shuffle(order.begin(), order.end(), rng);
                std::vector<int> step(lanes, 0);
                std::vector<u32> before_effective(lanes);
                for (int idx : order) {
                    Lane& l = lane[idx];
                    const IR::Inst* a = prog.atomics[step[idx]++];
                    assert(l.Eval(a->Arg(0)) == 0x48);  // vaddr + offset0
                    const u32 operand = l.Eval(a->Arg(1));
                    l.atomic_result[a] = mem;
                    const u32 next = Apply(a->GetOpcode(), mem, operand);
                    const bool effective = (a->GetOpcode() == O::SharedAtomicSMax32 ||
                                            a->GetOpcode() == O::SharedAtomicSMin32) ==
                                           (s32(l.data) >= 0);
                    if (effective) before_effective[idx] = mem;
                    else assert(next == mem && "identity operand must not change memory");
                    mem = next;
                }
                // ±0 compare equal; any zero is an acceptable result when the expectation is zero.
                assert(F(mem) == expect);
                if (rtn)
                    for (int i = 0; i < lanes; ++i)
                        assert(lane[i].Eval(prog.ret->Arg(1)) == before_effective[i]);
                ++runs;
            }
        }
    }
    std::printf("PASS: DS_MIN/MAX[_RTN]_F32 as paired integer atomics, %d interleaved runs\n", runs);
}
