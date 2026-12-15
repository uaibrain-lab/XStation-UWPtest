# SPDX-License-Identifier: GPL-2.0-or-later
"""Dropped draws/dispatches are counted at their source, reported, and BB_STRICT stops on them."""
from pathlib import Path
import os, re, subprocess, sys, tempfile
root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
gpu = root / 'gpu/shadps4'
base = gpu / 'video_core/renderer_vulkan'
cache = (base / 'vk_pipeline_cache.cpp').read_text()

def body(start, end_marker='\n}\n'):
    i = cache.index(start)
    return cache[i:cache.index(end_marker, i)]

# Both synchronous translation failures in GetProgram are recorded before returning.
prog = body('PipelineCache::Result PipelineCache::GetProgram(')
fails = re.findall(r'if \(!module\) \{\s*SkippedWork::Record\(SkippedWork::Cause::ShaderRejected, params\.hash\);\s*return \{\};', prog)
assert len(fails) == 2, fails
assert prog.count('SkippedWork::Record') == 2  # pending async jobs and worker lookups are not failures
# Driver failures: at creation and on every later use of the emptied key, graphics and compute.
gfx = body('const GraphicsPipeline* PipelineCache::GetGraphicsPipeline(')
cmp = body('const ComputePipeline* PipelineCache::GetComputePipeline(')
for b in (gfx, cmp):
    assert b.count('SkippedWork::Record(SkippedWork::Cause::DriverFailed') == 2
    assert 'else if (!it->second)' in b
rec = body('void Record(Cause cause, u64 hash) {')
assert 'if (Strict())' in rec and 'ASSERT_MSG(false' in rec
assert rec.index('LOG_ERROR') < rec.index('if (Strict())')  # the reason is logged before stopping

header = (base / 'vk_skipped_work.h').read_text()
with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp) / 'skipped.cpp'
    src.write_text(r'''
#include <cassert>
#include "video_core/renderer_vulkan/vk_skipped_work.h"
using namespace Vulkan::SkippedWork;
int main() {
    Tracker t;
    using C = Tracker::Clock;
    const auto t0 = C::time_point{} + std::chrono::hours{1};
    assert(!t.ReportDue(t0));                          // nothing skipped: no report
    assert(t.Record(Cause::ShaderRejected, 0xabc));    // first for this program
    assert(!t.Record(Cause::ShaderRejected, 0xabc));   // repeated draw of the same program
    assert(t.Record(Cause::DriverFailed, 0xabc));      // same hash, other cause: distinct
    assert(t.Record(Cause::ShaderRejected, 0xdef));
    auto s = t.Snapshot();
    assert(s.skips[0] == 3 && s.distinct[0] == 2 && s.skips[1] == 1 && s.distinct[1] == 1);
    assert(t.ReportDue(t0));                            // first report immediately
    t.Record(Cause::DriverFailed, 0x1);
    assert(!t.ReportDue(t0 + std::chrono::seconds{1})); // rate limited
    assert(t.ReportDue(t0 + std::chrono::seconds{2}));  // changed and period elapsed
    assert(!t.ReportDue(t0 + std::chrono::seconds{10}));// unchanged: silent
    assert(!Strict());                                  // opt-in only
}
''')
    exe = src.with_suffix('')
    subprocess.run([os.getenv('CXX', 'c++'), '-std=c++20', '-I', str(gpu), '-I', str(gpu.parent / 'shim'),
                    src, '-o', exe], check=True)
    env = dict(os.environ); env.pop('BB_STRICT', None)
    subprocess.run([exe], check=True, env=env)
print('PASS: skipped GPU work accounting (sources, reporting, BB_STRICT opt-in)')
