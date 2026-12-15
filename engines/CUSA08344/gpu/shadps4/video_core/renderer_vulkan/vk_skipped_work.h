// SPDX-License-Identifier: GPL-2.0-or-later
// Detroit (2026-12-15): account for GPU work that is dropped instead of executed.
//
// A rejected shader translation or a pipeline the driver could not create makes the draw or
// dispatch that needs it return early. That keeps the game running but the frame is silently
// incomplete. Every such skip is counted here at its source, the first skip of each program or
// pipeline hash is logged, and a cumulative summary is logged at most every two seconds while
// the counts change. BB_STRICT=1 stops at the first skip instead (test runs: a missing pass must
// not look like a passing run).

#pragma once

#include <array>
#include <atomic>
#include <chrono>
#include <cstdlib>
#include <mutex>
#include <unordered_set>

#include "common/types.h"

namespace Vulkan::SkippedWork {

enum class Cause : u32 {
    ShaderRejected = 0, ///< GetProgram produced no module (translation rejected, unsupported caps)
    DriverFailed = 1,   ///< the driver could not create the pipeline
};
constexpr size_t NumCauses = 2;

struct Totals {
    std::array<u64, NumCauses> skips{};    ///< draws/dispatches dropped
    std::array<u64, NumCauses> distinct{}; ///< distinct program/pipeline hashes behind them
};

/// Counting core, independent of logging and of the clock (unit-tested).
class Tracker {
public:
    using Clock = std::chrono::steady_clock;
    static constexpr auto ReportPeriod = std::chrono::seconds{2};

    /// Counts one skip. True when it is the first for this (cause, hash).
    bool Record(Cause cause, u64 hash) {
        const auto index = static_cast<size_t>(cause);
        skips[index].fetch_add(1, std::memory_order_relaxed);
        std::scoped_lock lk{mutex};
        if (!seen[index].insert(hash).second) {
            return false;
        }
        ++distinct[index];
        return true;
    }

    Totals Snapshot() const {
        Totals totals;
        std::scoped_lock lk{mutex};
        for (size_t i = 0; i < NumCauses; ++i) {
            totals.skips[i] = skips[i].load(std::memory_order_relaxed);
            totals.distinct[i] = distinct[i];
        }
        return totals;
    }

    /// True when a summary is due: counts changed and the period elapsed since the last one.
    bool ReportDue(Clock::time_point now) {
        std::scoped_lock lk{mutex};
        u64 total = 0;
        for (const auto& count : skips) {
            total += count.load(std::memory_order_relaxed);
        }
        if (total == reported_total || (has_reported && now - last_report < ReportPeriod)) {
            return false;
        }
        reported_total = total;
        last_report = now;
        has_reported = true;
        return true;
    }

private:
    std::array<std::atomic<u64>, NumCauses> skips{};
    std::array<u64, NumCauses> distinct{};
    std::array<std::unordered_set<u64>, NumCauses> seen;
    mutable std::mutex mutex;
    u64 reported_total = 0;
    Clock::time_point last_report{};
    bool has_reported = false;
};

inline bool Strict() {
    static const bool strict = [] {
        const char* env = std::getenv("BB_STRICT");
        return env && env[0] == '1';
    }();
    return strict;
}

inline Tracker& Global() {
    static Tracker tracker;
    return tracker;
}

/// Logging entry point, defined in vk_pipeline_cache.cpp (needs the logger and assert).
void Record(Cause cause, u64 hash);

} // namespace Vulkan::SkippedWork
