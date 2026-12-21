#!/usr/bin/env python3
"""Detroit: the pipeline-cache preload reports progress to the host HUD through the
tlou_shader_warmup_status ABI (state, total, done, graphics, compute, stale, deferred, ms, reason)."""
from pathlib import Path
import re

root = Path(__file__).resolve().parents[3]
eng = root / 'engines/CUSA08344'
ser = (eng / 'gpu/shadps4/video_core/renderer_vulkan/vk_pipeline_serialization.cpp').read_text()
storage = (eng / 'gpu/shadps4/video_core/cache_storage.cpp').read_text()
entry = (eng / 'src/tlou194_uwp_entry.c').read_text()
host = (root / 'source/game_app.cpp').read_text()

# Exports the host looks up by name; both are needed before it polls the status.
assert '__declspec(dllexport) uint32_t __cdecl tlou_shader_warmup_status(uint64_t*out,uint32_t count){return xstation_gpu_shader_preload(out,count);}' in entry
assert '__declspec(dllexport) void __cdecl tlou_shader_warmup_configure(uint32_t mode,uint64_t a,uint64_t b,uint64_t(__cdecl*memory)(void))' in entry
assert 'GetProcAddress(runtimeModule,"tlou_shader_warmup_status")' in host
assert 'GetProcAddress(runtimeModule,"tlou_shader_warmup_configure")' in host
assert 'shaderWarmupStatus(warmup,10)==1' in host and 'warmup[0]==1' in host and 'warmup[0]==2' in host

warm = ser[ser.index('void PipelineCache::WarmUp() {'):ser.index('u32 PipelineCache::BuildPreloaded(')]
# Every early return finishes the progress, so the HUD never stays on "Preparing shaders".
body = warm[warm.index('{') + 1:warm.index('ForEachBlob(')]  # returns after it are in the blob callback
returns = [m.start() for m in re.finditer(r'\breturn;', body)]
assert len(returns) == 4, len(returns)
for r in returns:
    assert 'PreloadProgress::Finish(' in body[max(0, r - 80):r], body[max(0, r - 120):r]
assert 'PreloadProgress::Finish(0);' in warm
assert 'PreloadProgress::total = Storage::DataBase::Instance().CountBlobs(Storage::BlobType::PipelineKey);' in warm
assert warm.index('CountBlobs(') < warm.index('ForEachBlob(')
# Progress counts once per pipeline: in the reading loop when built there, in BuildPreloaded otherwise.
assert 'if (!preload_jobs) {\n                ++PreloadProgress::done;' in warm
build = ser[ser.index('u32 PipelineCache::BuildPreloaded('):]
assert 'PreloadProgress::done.fetch_add(1' in build[:build.index('std::vector<std::jthread> pool;')]

bridge = ser[ser.index('extern "C" uint32_t xstation_gpu_shader_preload('):]
for i, name in enumerate(['state.load', 'total', 'done', 'graphics', 'compute', 'stale']):
    assert f'out[{i}] = P::{name}' in bridge, name
assert 'out[6] = 0;' in bridge and 'out[8] = P::reason;' in bridge and 'return 1;' in bridge

count = storage[storage.index('u64 DataBase::CountBlobs(BlobType type) {'):]
count = count[:count.index('\n}\n')]
assert 'directory_iterator{cache_path, ec}' in count and 'IOFile' not in count and 'Read(' not in count
print('PASS: Detroit shader preload progress')
