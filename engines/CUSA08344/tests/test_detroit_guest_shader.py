# SPDX-License-Identifier: GPL-2.0-or-later
"""Fault-inject module creation in the production guest/cache shader paths."""
import os
from pathlib import Path
import subprocess
import tempfile

gpu = Path(__file__).resolve().parents[1] / 'gpu/shadps4'
base = gpu / 'video_core/renderer_vulkan'
util = (base / 'vk_shader_util.cpp').read_text()
cache = (base / 'vk_pipeline_cache.cpp').read_text()
policy = cache[cache.index('static bool SupportsShaderAtomics'):cache.index('vk::ShaderModule PipelineCache::TranslateModule')]
compile_path = util[util.index('static vk::ShaderModule CompileSPVImpl'):util.index('} // namespace Vulkan')]
toggle = util[util.index('bool LegacyShadowPatchEnabled'):util.index('bool PatchSharedAtomicShadow')]
# Check all publication points, including background translations and failed replacements.
assert cache.index('if (!SupportsShaderAtomics(') < cache.index('SPIRV::EmitSPIRV(')
assert cache.index('job.failed = !job.module;') < cache.index('if (job->failed)') < cache.index('RegisterShaderBinary(')
for target in ('const auto module = TranslateModule(', 'CompileModule(new_program->info', 'module = CompileModule(new_info'):
    tail = cache[cache.index(target):]
    assert tail.split(';', 1)[1].lstrip().startswith('if (!module) {\n')
assert 'return sel.infos[0] && sel.modules[0];' in cache
assert 'if (!sel.modules[stage_out_idx])' in cache
replace = cache[cache.index('PipelineCache::ReplaceShader('):]
assert replace.index('if (!replacement)') < replace.index('destroyShaderModule')
code = r"""
#include <algorithm>
#include <array>
#include <atomic>
#include <cassert>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>
#include "video_core/renderer_vulkan/vk_cached_shader.h"
using Vulkan::HasSpirvFraming;
using u32 = uint32_t;
namespace Shader {
struct Info { bool uses_buffer_int64_atomics, uses_shared_int64_atomics; };
struct Profile { bool supports_buffer_int64_atomics, supports_shared_int64_atomics; };
}
namespace vk {
enum class Result { eSuccess, eErrorOutOfDeviceMemory, eErrorDeviceLost };
using ShaderModule = int;
struct ShaderModuleCreateInfo { size_t codeSize; const u32* pCode; };
struct Device {
    Result status;
    int module;
    int* calls;
    auto createShaderModule(const ShaderModuleCreateInfo& info) {
        ++*calls;
        assert(info.codeSize == 24 && info.pCode[3] == 12);
        return std::pair{status, module};
    }
};
}
#define ASSERT_MSG(ok, ...) do { if (!(ok)) throw 23; } while (0)
int scans = 0;
bool PatchSharedAtomicShadow(std::span<const u32>, std::vector<u32>&) { ++scans; return false; }
""" + toggle + policy + compile_path + r"""
int main(int argc, char**) {
    using R = vk::Result;
    for (int i=0; i<4; ++i) for (int p=0; p<4; ++p) {
        Shader::Info info{bool(i&1),bool(i&2)};
        Shader::Profile profile{bool(p&1),bool(p&2)};
        assert(SupportsShaderAtomics(info,profile) == ((i & ~p) == 0));
    }
    const u32 valid[]{0x07230203u,0x10000,0,12,0,0x10000};
    int calls = 0;
    vk::Device d{R::eErrorOutOfDeviceMemory,0,&calls};
    assert(!TryCompileGuestSPV({},d) && !calls);
    assert(!TryCompileGuestSPV(valid,d) && calls == 1);
    assert(scans == (argc == 2));
    assert(!TryCompileCachedSPV(valid,d));
    d.status = R::eSuccess;
    assert(!TryCompileGuestSPV(valid,d));
    d.module = 17;
    assert(TryCompileGuestSPV(valid,d) == 17);
    d.status = R::eErrorDeviceLost;
    try { TryCompileGuestSPV(valid,d); assert(false); } catch (int code) { assert(code == 23); }
    d.status = R::eErrorOutOfDeviceMemory;
    try { CompileSPV(valid,d); assert(false); } catch (int code) { assert(code == 23); }
}
"""
with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp) / 'guest.cpp'
    src.write_text(code)
    exe = src.with_suffix('')
    subprocess.run([os.getenv('CXX', 'c++'), '-std=c++20', '-I', gpu, src, '-o', exe], check=True)
    for toggle in (None, '0', '1', '10'):
        env = os.environ.copy()
        env.pop('BB_SHADOW_FIX', None)
        if toggle is not None:
            env['BB_SHADOW_FIX'] = toggle
        run = subprocess.run([exe] + (['enabled'] if toggle == '1' else []),
                             cwd=tmp, env=env, capture_output=True, text=True)
        assert run.returncode == 0, run.stderr
print('PASS: atomics feature matrix, rejection/retry, device loss, publication and legacy opt-in')

# Explicitly unsupported guest code must take the ordinary rejection path,
# not a process-wide assert. Internal asserts are intentionally unchanged.
recompiler_h = (gpu / 'shader_recompiler/recompiler.h').read_text()
recompiler_cpp = (gpu / 'shader_recompiler/recompiler.cpp').read_text()
translator = (gpu / 'shader_recompiler/frontend/translate/translate.cpp').read_text()
raster = (base / 'vk_rasterizer.cpp').read_text()
guard = recompiler_h[recompiler_h.index('struct TranslationRejected'):
                     recompiler_h.index('struct Pools')]
assert 'RejectFailedTranslation(code.empty());' in recompiler_cpp
assert recompiler_cpp.count('RejectFailedTranslation(program.info.translation_failed);') == 2
assert 'ASSERT_MSG(!program.info.translation_failed' not in recompiler_cpp
assert 'if (info.translation_failed)' in translator
assert 'catch (const Shader::TranslationRejected&)' in cache
failure = cache[cache.index('catch (const Shader::TranslationRejected&)'):]
assert failure.index('spv.clear();') < failure.index('return {};')
assert failure.index('return {};') < failure.index('TryCompileGuestSPV(')
skip = raster[raster.index('static bool SkipComputeHash('):
              raster.index('void Rasterizer::DispatchDirect(')]
assert 'env ? env : ""' in skip
for inherited in ('38c7b95b', '5fe5af59', 'c78d8517'):
    assert inherited not in skip
with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp) / 'translation_rejection.cpp'
    src.write_text('#include <cassert>\nnamespace Shader {\n' + guard + r"""
}
int main() {
    int rejected = 0;
    for (int i = 0; i < 4; ++i) {
        try { Shader::RejectFailedTranslation(i % 2 == 0); }
        catch (const Shader::TranslationRejected&) { ++rejected; }
    }
    assert(rejected == 2);
    Shader::RejectFailedTranslation(false);
}
""")
    exe = src.with_suffix('')
    subprocess.run([os.getenv('CXX','c++'), '-std=c++20', src, '-o', exe], check=True)
    subprocess.run([exe], check=True)
print('PASS: explicit translation rejection, repeated retry and Detroit-only skip default')
