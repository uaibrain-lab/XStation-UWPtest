// SPDX-License-Identifier: GPL-2.0-or-later
// A guest instruction the translator does not support must reject the shader (typed exception,
// catchable as std::exception) instead of asserting, which shut the emulator down. Built
// against one title's vendored translator (God of War / The Last of Us).
#include <cassert>
#include <cstdio>
#include <exception>
#include "shader_recompiler/frontend/translate/translate.h"
#include "shader_recompiler/profile.h"
#include "shader_recompiler/recompiler.h"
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

void assert_fail_impl() { std::fputs("assert_fail_impl reached\n", stderr); std::abort(); }
void unreachable_impl() { std::abort(); }
namespace Common::Log {
bool ShouldLog(Level) { return false; }
void Write(std::string_view, Level, const char*, int, const char*, std::string&&) {}
} // namespace Common::Log

using namespace Shader;

int main() {
    Common::ObjectPool<IR::Inst> pool;
    IR::Block block{pool};
    Info info{};
    RuntimeInfo runtime{};
    Profile profile{};
    info.hw_stage = runtime.hw_stage = HwStage::Compute;
    info.sw_stage = runtime.sw_stage = SwStage::Compute;
    Gcn::Translator tr{info, runtime, profile};

    // An opcode no title translates (GWS ops are not implemented anywhere), then a plain move.
    Gcn::GcnInst bad{};
    bad.opcode = Gcn::Opcode::DS_GWS_INIT;
    bad.inst_class = Gcn::InstClass::GdsSync;
    bad.category = Gcn::InstCategory::DataShare;
    Gcn::GcnInst mov{};
    mov.opcode = Gcn::Opcode::S_MOV_B32;
    mov.inst_class = Gcn::InstClass::ScalarMov;
    mov.category = Gcn::InstCategory::ScalarALU;
    mov.src[0].field = Gcn::OperandField::LiteralConst;
    mov.src[0].code = 7;
    mov.dst[0].field = Gcn::OperandField::ScalarGPR;
    mov.dst[0].code = 3;
    mov.src_count = 1;
    const Gcn::GcnInst list[] = {bad, mov};
    tr.Translate(&block, 0, IR::Condition::True, std::span{list});
    assert(info.translation_failed);
    for (const auto& i : block.Instructions())
        assert(i.GetOpcode() != IR::Opcode::SetScalarRegister && "no IR after the rejected opcode");

    bool typed = false, generic = false;
    try {
        RejectFailedTranslation(info.translation_failed);
    } catch (const TranslationRejected&) {
        typed = true;
    }
    try {
        RejectFailedTranslation(true);
    } catch (const std::exception&) {
        generic = true; // the TLOU translation workers catch std::exception
    }
    RejectFailedTranslation(false); // no-op when translation succeeded
    assert(typed && generic);
    std::puts("PASS: unsupported guest opcode rejects the shader without asserting");
}
