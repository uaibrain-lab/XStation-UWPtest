"""Compile the real DownloadMemory method against a controlled, CPU-only adapter."""
from pathlib import Path
import os
import shlex
import subprocess
import tempfile
import unittest

engine = Path(__file__).resolve().parents[1]
source = engine / "gpu/shadps4/video_core/buffer_cache/buffer_cache.cpp"


class ReadbackTest(unittest.TestCase):
    def test_production_method_preserves_dirty_batch_until_write_succeeds(self):
        code = source.read_text()
        start = code.index("bool BufferCache::DownloadMemory(")
        end = code.index("\nnamespace {", start)
        fixture = r"""
#include <algorithm>
#include <array>
#include <atomic>
#include <bit>
#include <cassert>
#include <cstdint>
#include <vector>
using u8 = std::uint8_t;
using u64 = std::uint64_t;
using VAddr = std::uintptr_t;
namespace boost::container {
template<class T, std::size_t> using small_vector = std::vector<T>;
}
namespace vk { struct BufferCopy { u64 srcOffset, dstOffset, size; }; }
namespace VideoCore { enum class MemoryType { HostCached }; }
namespace BbStats {
enum { t_readback };
struct Timer { explicit Timer(int) {} ~Timer() {} };
std::atomic<unsigned> readbacks{};
}
bool ReadbackTraceEnabled() { return false; }
void ReadbackTraceCopy(VAddr, u64) {}
struct Buffer {
    bool shared_memory = false;
    VAddr cpu_addr = 0x10000;
    std::vector<u8> mapped_data;
    unsigned invalidations = 0;
    void Invalidate(u64 offset, u64 size) {
        assert(offset == 16 && size == 128);
        ++invalidations;
    }
};
struct DirtyRanges {
    std::vector<std::array<u64, 2>> regions{{0x10008, 4}, {0x10018, 4}};
    template<class Fn> void ForEachInRange(VAddr address, u64 size, Fn fn) {
        for (const auto& [base, length] : regions) {
            const auto first = std::max<u64>(base, address);
            const auto last = std::min<u64>(base + length, address + size);
            if (first < last) fn(first, last);
        }
    }
    void Subtract(VAddr address, u64 size) {
        const auto count = std::erase(regions, std::array<u64, 2>{address, size});
        assert(count == 1);
    }
};
struct Tracker {
    bool dirty = true;
    template<bool clear, class Fn> void ForEachDownloadRange(VAddr address, u64 size, Fn fn) {
        static_assert(!clear);
        if (dirty) fn(address, size);
    }
    void UnmarkRegionAsGpuModified(VAddr, u64) { dirty = false; }
    void MarkRegionAsCpuModified(VAddr, u64) {}
};
struct Pool {
    Buffer staging;
    std::array<u8, 128> copied{};
    bool mapped = true;
    struct Ref { Buffer* buffer; u64 offset, size; u8* mapped; };
    Ref Request(u64 size, VideoCore::MemoryType) {
        assert(size == copied.size());
        return {&staging, 16, size, mapped ? copied.data() : nullptr};
    }
};
struct Runtime {
    Pool* pool;
    u64 LatestWriter(VAddr, u64) { return 0; }
    void CopyBuffer(const Buffer*, Buffer*, const std::vector<vk::BufferCopy>& copies) {
        assert(copies.size() == 2);
        assert(copies[0].dstOffset == 16 && copies[1].dstOffset == 80);
        pool->copied[0] = 42;
        pool->copied[64] = 77;
    }
};
struct Scheduler {
    unsigned finishes = 0;
    void Finish() { ++finishes; }
    bool IsFree(u64) { return true; }
    void Wait(u64) {}
};
struct AddressSpace { bool Get(u64) { return false; } };
struct Backing {
    unsigned calls = 0, fail_on = 0;
    std::array<u8, 2> written{};
    bool TryWriteBacking(u8* p, const u8* bytes, u64 size) {
        assert(size == 4);
        const auto address = reinterpret_cast<VAddr>(p);
        assert(address == 0x10008 || address == 0x10018);
        if (++calls == fail_on) return false;
        written[address == 0x10008 ? 0 : 1] = *bytes;
        return true;
    }
};
struct BufferCache {
    DirtyRanges gpu_modified_ranges;
    Tracker tracker;
    Tracker* memory_tracker = &tracker;
    Pool staging_pool;
    Runtime runtime{&staging_pool};
    Scheduler scheduler;
    AddressSpace address_space;
    Backing backing;
    Backing* memory = &backing;
    static constexpr unsigned arena_page_bits = 12;
    bool FastReadback(const Buffer*, Buffer*, const std::vector<vk::BufferCopy>&) {
        return false;
    }
    bool DownloadMemory(const Buffer*, VAddr, u64);
};
"""
        cases = r"""
int main() {
    constexpr VAddr base = 0x10000;
    Buffer arena;
    for (unsigned fail_on : {1u, 2u}) {
        BufferCache c;
        c.backing.fail_on = fail_on;
        assert(!c.DownloadMemory(&arena, base, 0x1000));
        assert(c.tracker.dirty && c.gpu_modified_ranges.regions.size() == 2);
        assert(c.backing.calls == fail_on);
        assert(c.backing.written[0] == (fail_on == 2 ? 42 : 0));
        assert(c.backing.written[1] == 0);
        assert(c.DownloadMemory(&arena, base, 0x1000));
        assert(!c.tracker.dirty && c.gpu_modified_ranges.regions.empty());
        assert(c.backing.written[0] == 42 && c.backing.written[1] == 77);
        assert(c.scheduler.finishes == 2 && c.staging_pool.staging.invalidations == 2);
        assert(c.DownloadMemory(&arena, base, 0x1000)); // nothing to copy
        assert(c.scheduler.finishes == 2);
    }
    BufferCache c;
    c.staging_pool.mapped = false;
    assert(!c.DownloadMemory(&arena, base, 0x1000));
    assert(c.tracker.dirty && c.gpu_modified_ranges.regions.size() == 2);
    assert(c.backing.calls == 0 && c.scheduler.finishes == 0);
    c.staging_pool.mapped = true;
    assert(c.DownloadMemory(&arena, base, 0x1000));
    assert(!c.tracker.dirty && c.gpu_modified_ranges.regions.empty());
}
"""
        with tempfile.TemporaryDirectory() as d:
            cpp = Path(d) / "readback.cpp"
            binary = Path(d) / "readback"
            cpp.write_text(fixture + code[start:end] + cases)
            subprocess.run(
                [*shlex.split(os.environ.get("CXX", "c++")), "-std=c++20",
                 "-Wall", "-Wextra", "-Werror", str(cpp), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
