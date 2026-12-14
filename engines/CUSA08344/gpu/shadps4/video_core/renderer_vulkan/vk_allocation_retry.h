// SPDX-License-Identifier: GPL-2.0-or-later
#pragma once
#include <vulkan/vulkan.h>

namespace Vulkan {
inline constexpr bool IsRecoverableAllocationError(VkResult result) {
    return result == VK_ERROR_OUT_OF_DEVICE_MEMORY || result == VK_ERROR_OUT_OF_HOST_MEMORY;
}

// Bounded retry. Never retry device loss, unsupported formats or unrelated errors.
template <typename MakeRoom, typename Allocate>
VkResult RetryAllocationWithRoom(VkResult result, MakeRoom make_room, Allocate allocate) {
    for (int attempt = 0; attempt < 3 && IsRecoverableAllocationError(result); ++attempt) {
        if (!make_room(attempt)) break;
        result = allocate();
    }
    return result;
}
} // namespace Vulkan
