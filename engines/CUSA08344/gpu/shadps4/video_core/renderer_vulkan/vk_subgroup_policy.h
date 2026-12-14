// SPDX-License-Identifier: GPL-2.0-or-later
#pragma once
#include <cstdint>

namespace Vulkan {
// Vulkan permits RequiredSubgroupSizeCreateInfo only for stages included in
// requiredSubgroupSizeStages and sizes within [minSubgroupSize,maxSubgroupSize].
// Native wave size alone does not imply permission to attach that structure.
constexpr bool CanRequireWave64(bool size_control, uint32_t min_size, uint32_t max_size,
                                uint32_t required_size_stages, uint32_t stage) noexcept {
    return size_control && min_size <= 64 && max_size >= 64 &&
           stage != 0 && (stage & (stage - 1)) == 0 &&
           (required_size_stages & stage) == stage;
}
} // namespace Vulkan
