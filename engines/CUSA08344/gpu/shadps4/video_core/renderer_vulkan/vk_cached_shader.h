// SPDX-License-Identifier: GPL-2.0-or-later
#pragma once
#include <cstdint>
#include <cstddef>
#include <span>

namespace Vulkan {
// Cheap framing check before the driver's parser and our optional shader
// patcher. This is not full SPIR-V semantic validation.
inline bool HasSpirvFraming(std::span<const uint32_t> code) {
    if (code.size() <= 5 || code[0] != 0x07230203u || !code[3] || code[4]) return false;
    for (size_t at=5; at<code.size();) {
        const uint32_t words=code[at]>>16;
        if (!words || words>code.size()-at) return false;
        switch (code[at]&0xffffu) {
        case 65: if(words<5)return false;break; // OpAccessChain
        case 128: if(words!=5)return false;break; // OpIAdd
        case 172: if(words!=5)return false;break; // OpUGreaterThan
        case 234: if(words!=7)return false;break; // OpAtomicIAdd
        default:break;
        }
        at+=words;
    }
    return true;
}
} // namespace Vulkan
