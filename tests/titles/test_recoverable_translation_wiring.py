# SPDX-License-Identifier: GPL-2.0-or-later
"""God of War / The Last of Us: rejected translations reach the pipeline cache as "no module"."""
from pathlib import Path
import re, sys
root = Path(__file__).resolve().parents[2]
for title in ('CUSA07408', 'CUSA00552'):
    g = root / f'engines/{title}/gpu/shadps4'
    rec = (g / 'shader_recompiler/recompiler.cpp').read_text()
    assert 'ASSERT_MSG(!program.info.translation_failed' not in rec, title
    assert rec.count('RejectFailedTranslation(program.info.translation_failed);') == 2, title
    hdr = (g / 'shader_recompiler/recompiler.h').read_text()
    assert 'struct TranslationRejected : std::runtime_error' in hdr, title
    cache = (g / 'video_core/renderer_vulkan/vk_pipeline_cache.cpp').read_text()
    tm = cache[cache.index('vk::ShaderModule PipelineCache::TranslateModule('):]
    tm = tm[:tm.index('\n}\n')]
    assert 'catch (const Shader::TranslationRejected&)' in tm and 'return {};' in tm, title
    cm = cache[cache.index('vk::ShaderModule PipelineCache::CompileModule('):]
    cm = cm[:cm.index('\n}\n')]
    assert cm.index('if (!module)') < cm.index('RegisterShaderBinary'), title  # failures not cached
    gp = cache[cache.index('PipelineCache::Result PipelineCache::GetProgram('):]
    gp = gp[:gp.index('\nstd::optional<vk::ShaderModule> PipelineCache::ReplaceShader')]
    assert 'if (rejected_programs.contains(params.hash))' in gp, title
    assert gp.count('rejected_programs.insert(params.hash);') == 1, title
    # Each CompileModule result is checked before it is registered as a permutation.
    for m in re.finditer(r'CompileModule\([^;]*\);\n', gp):
        assert gp[m.end():m.end() + 80].lstrip().startswith('if (!module)'), (title, gp[m.start():m.end() + 80])
    # Background translations that come back without a module are failed jobs.
    assert 'job.failed = !job.module;' in cache or 'job.failed = true;\n                    return;' in cache, title
    assert 'std::unordered_set<u64> rejected_programs;' in (g / 'video_core/renderer_vulkan/vk_pipeline_cache.h').read_text()
# God of War keeps its default compute skip list (boot GPU hang protection).
gow = (root / 'engines/CUSA07408/gpu/shadps4/video_core/renderer_vulkan/vk_rasterizer.cpp').read_text()
assert '"38c7b95b,5fe5af59,c78d8517"' in gow
print('PASS: GoW/TLOU translation rejection wiring')
